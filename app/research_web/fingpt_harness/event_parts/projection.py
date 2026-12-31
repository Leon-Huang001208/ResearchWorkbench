"""Session summary, detail projection, and quality summary builders for FinGPT harness."""

from __future__ import annotations

import copy
from typing import Any

from .inputs import (
    SESSION_FAMILY_EXTERNAL,
    VALID_TURN_KINDS,
    _safe_int,
    apply_file_attributions,
    normalize_reasoning_effort,
)
from .source_normalization import deduplicate_sources
from .tool_formatting import (
    _FRIENDLY_TOOL_LABELS,
    classify_tool_timeline_kind,
    extract_skill_identity,
    format_tool_summary,
    is_meta_discovery_tool,
    normalize_harness_display_name,
    unwrap_mcp_error_message,
    unwrap_tool_call,
)


def _synthesize_legacy_timeline_for_turn(
    turn_id: str,
    steps: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Project clean timeline entries from historical turns that only persisted `steps`."""
    out: list[dict[str, Any]] = []
    seq = 1
    for step in steps:
        if not isinstance(step, dict) or step.get("turn_id") != turn_id:
            continue
        skind = str(step.get("kind") or "step")
        raw_tool = step.get("tool_name")
        inner_tool, inner_args = (
            unwrap_tool_call(raw_tool, step.get("arguments")) if raw_tool else ("", None)
        )
        skill_id, skill_name = (
            extract_skill_identity(raw_tool, step.get("arguments")) if raw_tool else (None, None)
        )
        if skind == "steered":
            item_type = "system_milestone"
            t_kind = "steer"
            summary = str(step.get("summary") or step.get("title") or "用户中途纠偏")
        elif skind == "thinking":
            summary = str(step.get("summary") or "").strip()
            if not summary:
                continue
            item_type = "action"
            t_kind = "thinking"
        else:
            item_type = "action"
            t_kind = classify_tool_timeline_kind(inner_tool) if inner_tool else "tool_call"
            summary = (
                format_tool_summary(
                    inner_tool, inner_args, skill_name=skill_name, skill_id=skill_id
                )
                if inner_tool
                else str(step.get("title") or "执行步骤")
            )
        raw_status = str(step.get("status") or "completed").lower()
        t_status = (
            raw_status if raw_status in {"running", "completed", "failed", "info"} else "completed"
        )
        detail = step.get("result_summary") or step.get("summary")
        if t_status == "failed" and detail:
            detail = unwrap_mcp_error_message(detail)
        out.append(
            {
                "id": f"tl-legacy-{step.get('id') or seq}",
                "seq": seq,
                "turn_id": turn_id,
                "type": item_type,
                "kind": t_kind,
                "tool_name": inner_tool or None,
                "inner_tool_name": inner_tool or None,
                "skill_id": skill_id,
                "skill_name": skill_name,
                "status": t_status,
                "summary": summary[:400],
                "detail": str(detail)[:1200] if detail else None,
                "duration_ms": _safe_int(step.get("duration_ms")),
                "created_at": "",
            }
        )
        seq += 1
    return out


def project_session_summary(
    row: dict[str, Any], ledger: dict[str, Any] | None = None
) -> dict[str, Any]:
    turns = ledger.get("turns", []) if isinstance(ledger, dict) else []
    last_turn = copy.deepcopy(turns[-1]) if turns and isinstance(turns[-1], dict) else None
    if last_turn is not None and last_turn.get("harness_name"):
        last_turn["harness_name"] = normalize_harness_display_name(last_turn["harness_name"])
    mode = row.get("research_mode") or row.get("harness_mode") or "quick"
    deep_research = (
        bool(row["deep_research"])
        if isinstance(row.get("deep_research"), bool)
        else mode in {"deep", "agent"}
    )
    return {
        "id": row["id"],
        "title": row.get("title") or "新研究会话",
        "session_family": row.get("session_family") or SESSION_FAMILY_EXTERNAL,
        "harness_id": row.get("harness_id") or "",
        "harness_name": normalize_harness_display_name(
            row.get("harness_name") or row.get("harness_id") or ""
        ),
        "model": row.get("model") or "",
        "reasoning_effort": normalize_reasoning_effort(row.get("reasoning_effort")),
        "mode": mode,
        "deep_research": deep_research,
        "status": row.get("status") or "idle",
        "turn_count": len(turns),
        "last_turn_meta": last_turn,
        "created_at": float(row.get("created_at") or row.get("updated_at") or 0.0),
        "updated_at": float(row.get("updated_at") or 0.0),
    }


_NON_DATA_GAP_TOOLS = frozenset(
    {
        "read",
        "read_file",
        "view_file",
        "cat",
        "open_file",
        "write",
        "write_file",
        "write_to_file",
        "edit",
        "edit_file",
        "replace_file_content",
        "multi_replace_file_content",
        "apply_patch",
        "patch",
        "notebookedit",
        "glob",
        "grep",
        "ripgrep",
        "find_by_name",
        "grep_search",
        "list_dir",
        "ls",
        "find",
        "shell",
        "bash",
        "exec",
        "command",
        "terminal",
        "run_command",
        "run_shell_command",
        "todo",
        "todowrite",
        "todoread",
        "task",
        "agent",
        "reasoning",
        "thought",
        "thinking",
        "plan",
        "命令执行",
        "思考过程",
        "推理思考",
        "读取文件",
        "写入文件",
    }
)


def compute_quality_summary(
    ledger: dict[str, Any],
    workspace_files: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute source caliber breakdown and clean deduplicated Chinese warnings (no raw MCP dict leaks)."""
    sources = deduplicate_sources([s for s in ledger.get("sources", []) if isinstance(s, dict)])
    datahub_count = sum(1 for s in sources if s.get("source_kind") == "datahub")
    web_count = sum(1 for s in sources if s.get("source_kind") == "web")
    doc_sources = sum(1 for s in sources if s.get("source_kind") == "document")
    input_docs = sum(
        1
        for f in (workspace_files or [])
        if isinstance(f, dict) and f.get("category") in {"uploads", "references"}
    )
    document_count = max(doc_sources, input_docs)

    # Group deduplicated tools by normalized Chinese reason to avoid noisy repeat lines.
    grouped_by_reason: dict[str, list[str]] = {}
    for step in ledger.get("steps", []):
        if not isinstance(step, dict) or step.get("status") != "failed":
            continue
        step_kind = str(step.get("kind") or "").strip().lower()
        if step_kind == "thinking":
            continue
        raw_tool = step.get("tool_name")
        inner_tool, _ = (
            unwrap_tool_call(raw_tool, step.get("arguments")) if raw_tool else ("", None)
        )
        tool_low = inner_tool.lower()
        raw_title = str(step.get("title") or inner_tool or "工具调用").strip()
        title_low = raw_title.lower()
        if (
            is_meta_discovery_tool(tool_low)
            or tool_low in _NON_DATA_GAP_TOOLS
            or title_low in _NON_DATA_GAP_TOOLS
            or classify_tool_timeline_kind(inner_tool or raw_title)
            in {"command", "file_read", "file_write", "thinking", "skill"}
        ):
            continue
        raw_detail = str(step.get("result_summary") or step.get("summary") or "").strip()
        if (
            web_count > 0
            and not raw_detail
            and (
                "web_search" in tool_low
                or tool_low in {"web", "search"}
                or raw_title in {"联网搜索", "web_search", "Web Search"}
            )
        ):
            continue
        label = _FRIENDLY_TOOL_LABELS.get(tool_low) or (inner_tool or raw_title)
        reason = unwrap_mcp_error_message(raw_detail) if raw_detail else "未取得结果"
        bucket = grouped_by_reason.setdefault(reason, [])
        if label not in bucket:
            bucket.append(label)

    gaps: list[str] = []
    for reason, labels in grouped_by_reason.items():
        joined_labels = "、".join(labels[:5])
        if len(labels) > 5:
            joined_labels += f" 等 {len(labels)} 项"
        gaps.append(
            f"{joined_labels}（{reason}）"
            if reason != "未取得结果"
            else f"{joined_labels} 未取得结果"
        )
        if len(gaps) >= 10:
            break

    return {
        "source_count": len(sources),
        "datahub_count": datahub_count,
        "web_count": web_count,
        "document_count": document_count,
        "gaps": gaps,
    }


def project_session_detail(
    row: dict[str, Any],
    ledger: dict[str, Any],
    workspace_files: list[dict[str, Any]],
    *,
    active_turn_id: str | None = None,
    last_event_seq: int = 0,
    input_files: list[dict[str, Any]] | None = None,
    artifact_files: list[dict[str, Any]] | None = None,
    user_notes: dict[str, Any] | None = None,
    ai_notes: list[dict[str, Any]] | None = None,
    todo_progress: dict[str, Any] | None = None,
    todo_tree: list[dict[str, Any]] | None = None,
    ai_note_groups: list[dict[str, Any]] | None = None,
    organization: dict[str, Any] | None = None,
    mounted_capabilities: dict[str, Any] | None = None,
    has_configured_delivery_channels: bool = False,
) -> dict[str, Any]:
    """Project the unified SessionDetail JSON contract across M1-M3 + V2-M1 timeline & capabilities."""
    status = "running" if active_turn_id else (row.get("status") or "idle")
    if status == "running" and active_turn_id is None:
        status = "interrupted"

    deduped_sources = deduplicate_sources(
        [s for s in ledger.get("sources", []) if isinstance(s, dict)]
    )
    raw_steps = [s for s in ledger.get("steps", []) if isinstance(s, dict)]
    raw_timeline = [t for t in ledger.get("timeline", []) if isinstance(t, dict)]

    timeline_by_turn: dict[str, list[dict[str, Any]]] = {}
    for entry in raw_timeline:
        tid = str(entry.get("turn_id") or "")
        timeline_by_turn.setdefault(tid, []).append(copy.deepcopy(entry))
    for entries in timeline_by_turn.values():
        entries.sort(key=lambda item: int(item.get("seq") or 0))

    projected_turns: list[dict[str, Any]] = []
    turns_by_id: dict[str, dict[str, Any]] = {}
    for raw_t in ledger.get("turns", []):
        if not isinstance(raw_t, dict) or not raw_t.get("turn_id"):
            continue
        t_copy = copy.deepcopy(raw_t)
        if t_copy.get("harness_name"):
            t_copy["harness_name"] = normalize_harness_display_name(t_copy["harness_name"])
        raw_tk = str(t_copy.get("turn_kind") or "standard").strip().lower()
        t_copy["turn_kind"] = raw_tk if raw_tk in VALID_TURN_KINDS else "standard"
        if isinstance(t_copy.get("cross_review_meta"), dict):
            crm = t_copy["cross_review_meta"]
            if crm.get("target_harness_name"):
                crm["target_harness_name"] = normalize_harness_display_name(
                    crm["target_harness_name"]
                )
            if crm.get("reviewer_harness_name"):
                crm["reviewer_harness_name"] = normalize_harness_display_name(
                    crm["reviewer_harness_name"]
                )
        if isinstance(t_copy.get("collaboration_meta"), dict):
            cm = t_copy["collaboration_meta"]
            if isinstance(cm.get("lead"), dict) and cm["lead"].get("harness_name"):
                cm["lead"]["harness_name"] = normalize_harness_display_name(
                    cm["lead"]["harness_name"]
                )
            if isinstance(cm.get("branches"), list):
                for br in cm["branches"]:
                    if isinstance(br, dict) and br.get("harness_name"):
                        br["harness_name"] = normalize_harness_display_name(br["harness_name"])
        tid = str(t_copy["turn_id"])
        t_timeline = timeline_by_turn.get(tid)
        if not t_timeline:
            t_timeline = _synthesize_legacy_timeline_for_turn(tid, raw_steps)
        t_copy["timeline"] = t_timeline
        if (
            str(t_copy.get("status") or "") == "failed"
            and not str(t_copy.get("error") or "").strip()
        ):
            for st in reversed(raw_steps):
                if (
                    st.get("turn_id") == tid
                    and st.get("status") == "failed"
                    and str(st.get("summary") or "").strip()
                ):
                    t_copy["error"] = str(st.get("summary") or "").strip()
                    break
        projected_turns.append(t_copy)
        turns_by_id[tid] = t_copy

    all_timeline = (
        sorted(copy.deepcopy(raw_timeline), key=lambda item: int(item.get("seq") or 0))
        if raw_timeline
        else [item for t in projected_turns for item in t.get("timeline", [])]
    )

    file_attributions = (
        ledger.get("file_attributions") if isinstance(ledger.get("file_attributions"), dict) else {}
    )
    attributed_workspace_files = apply_file_attributions(workspace_files, file_attributions)

    from ..citations import reconcile_report_citations

    messages: list[dict[str, Any]] = []
    for msg in ledger.get("messages", []):
        if not isinstance(msg, dict):
            continue
        item = copy.deepcopy(msg)
        tid = item.get("turn_id")
        if item.get("role") == "assistant":
            if tid and tid in turns_by_id:
                turn_rec = turns_by_id[tid]
                item["turn_meta"] = copy.deepcopy(turn_rec)
                item["turn_kind"] = turn_rec.get("turn_kind", "standard")
                if isinstance(turn_rec.get("cross_review_meta"), dict):
                    item["cross_review_meta"] = copy.deepcopy(turn_rec["cross_review_meta"])
                if isinstance(turn_rec.get("collaboration_meta"), dict):
                    item["collaboration_meta"] = copy.deepcopy(turn_rec["collaboration_meta"])
            if not item.get("streaming") and deduped_sources and isinstance(item.get("text"), str):
                reconciled = reconcile_report_citations(
                    item["text"],
                    deduped_sources,
                    turn_id=str(tid or ""),
                    workspace_files=attributed_workspace_files,
                    allow_register=True,
                )
                item["text"] = reconciled.text
                deduped_sources = reconciled.sources
        messages.append(item)

    resolved_inputs = (
        copy.deepcopy(input_files)
        if input_files is not None
        else [
            {
                **copy.deepcopy(f),
                "included_in_turn": bool(f.get("included_in_turn", True)),
                "source_type": str(
                    f.get("source_type")
                    or ("upload" if f.get("category") == "uploads" else "knowledge")
                ),
            }
            for f in attributed_workspace_files
            if isinstance(f, dict) and f.get("category") in {"uploads", "references"}
        ]
    )
    resolved_artifacts = apply_file_attributions(
        (
            artifact_files
            if artifact_files is not None
            else [
                f
                for f in attributed_workspace_files
                if isinstance(f, dict) and f.get("category") == "artifacts"
            ]
        ),
        file_attributions,
    )
    resolved_user_notes = (
        copy.deepcopy(user_notes)
        if isinstance(user_notes, dict)
        else {"content": "", "inject_to_context": False, "updated_at": 0.0}
    )
    resolved_ai_notes = copy.deepcopy(ai_notes) if isinstance(ai_notes, list) else []
    resolved_todo_progress = (
        copy.deepcopy(todo_progress) if isinstance(todo_progress, dict) else None
    )
    if isinstance(todo_tree, list):
        resolved_todo_tree = copy.deepcopy(todo_tree)
    elif isinstance(resolved_todo_progress, dict) and isinstance(
        resolved_todo_progress.get("tree"), list
    ):
        resolved_todo_tree = copy.deepcopy(resolved_todo_progress["tree"])
    else:
        resolved_todo_tree = []
    if isinstance(resolved_todo_progress, dict):
        resolved_todo_progress["tree"] = copy.deepcopy(resolved_todo_tree)
    resolved_ai_note_groups = (
        copy.deepcopy(ai_note_groups) if isinstance(ai_note_groups, list) else []
    )
    resolved_notify_channels = [
        str(c).strip()
        for c in (ledger.get("notify_channel_ids") or [])
        if isinstance(c, str) and str(c).strip()
    ][:10]
    resolved_notify_on_complete = bool(ledger.get("notify_on_complete", False))
    resolved_org = (
        copy.deepcopy(organization)
        if isinstance(organization, dict)
        else {
            "pinned": bool(row.get("pinned", False)),
            "archived": bool(row.get("archived", False)),
            "folder_id": row.get("folder_id"),
        }
    )
    resolved_caps = (
        copy.deepcopy(mounted_capabilities)
        if isinstance(mounted_capabilities, dict)
        else {
            "mcp_modules": [
                {"id": "datahub", "label": "DataHub", "enabled": True},
                {"id": "pit", "label": "PIT", "enabled": True},
                {"id": "knowledge", "label": "知识库", "enabled": False},
                {"id": "reports", "label": "研报库", "enabled": True},
                {"id": "intel", "label": "情报日历", "enabled": True},
                {"id": "skills", "label": "Skills", "enabled": True},
            ],
            "active_skills": [],
            "pinned_skills": [],
            "as_of": row.get("as_of"),
        }
    )

    mode = row.get("research_mode") or row.get("harness_mode") or "quick"
    deep_research = (
        bool(row["deep_research"])
        if isinstance(row.get("deep_research"), bool)
        else mode in {"deep", "agent"}
    )

    session_error: str | None = None
    if status == "failed" and active_turn_id is None:
        latest_turn = projected_turns[-1] if projected_turns else None
        if isinstance(latest_turn, dict):
            turn_err = str(latest_turn.get("error") or "").strip()
            if turn_err:
                session_error = turn_err
            else:
                latest_tid = str(latest_turn.get("turn_id") or "")
                for st in reversed(raw_steps):
                    if (
                        st.get("turn_id") == latest_tid
                        and st.get("status") == "failed"
                        and str(st.get("summary") or "").strip()
                    ):
                        session_error = str(st.get("summary") or "").strip()
                        break

    return {
        "id": row["id"],
        "title": row.get("title") or "新研究会话",
        "session_family": SESSION_FAMILY_EXTERNAL,
        "harness_id": row.get("harness_id") or "",
        "harness_name": normalize_harness_display_name(
            row.get("harness_name") or row.get("harness_id") or ""
        ),
        "model": row.get("model") or "",
        "reasoning_effort": normalize_reasoning_effort(row.get("reasoning_effort")),
        "mode": mode,
        "deep_research": deep_research,
        "status": status,
        "error": session_error,
        "active_turn_id": active_turn_id,
        "last_event_seq": max(0, int(last_event_seq)),
        "can_cancel": bool(active_turn_id),
        "as_of": row.get("as_of"),
        "created_at": float(row.get("created_at") or row.get("updated_at") or 0.0),
        "updated_at": float(row.get("updated_at") or 0.0),
        "messages": messages,
        "plan": copy.deepcopy(ledger.get("plan", [])),
        "sources": deduped_sources,
        "steps": copy.deepcopy(raw_steps),
        "timeline": all_timeline,
        "workspace_files": attributed_workspace_files,
        "input_files": resolved_inputs,
        "artifact_files": resolved_artifacts,
        "user_notes": resolved_user_notes,
        "ai_notes": resolved_ai_notes,
        "todo_progress": resolved_todo_progress,
        "todo_tree": resolved_todo_tree,
        "ai_note_groups": resolved_ai_note_groups,
        "notify_on_complete": resolved_notify_on_complete,
        "notify_channel_ids": resolved_notify_channels,
        "has_configured_delivery_channels": bool(has_configured_delivery_channels),
        "organization": resolved_org,
        "mounted_capabilities": resolved_caps,
        "quality_summary": compute_quality_summary(ledger, workspace_files),
        "turns": projected_turns,
    }
