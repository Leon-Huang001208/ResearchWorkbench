"""Single-Chapter Subagent Rerun + Lead Synthesis Refresh for FinGPT Harness.

Allows users to re-execute one specific chapter/worker branch in the same workspace
(preserving sibling branches' artifacts, summaries, and statuses, optionally passing
targeted revision guidance) and refresh the lead synthesis report over all chapters.
"""

from __future__ import annotations

import asyncio
import copy
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from core.observability import get_logger

from .adapters import AcpAdapter, AcpHandshakeError, HarnessAdapter
from .collaboration import (
    _build_adapter_ctx,
    _make_adapter_for_spec,
    ensure_failed_branch_disclosure,
)
from .events import (
    HarnessRuntimeError,
    align_report_citations,
    append_source,
    classify_tool_timeline_kind,
    deduplicate_sources,
    empty_token_usage,
    extract_skill_identity,
    format_source_query_group,
    format_subagent_live_action,
    format_tool_summary,
    is_meta_discovery_tool,
    merge_token_usage,
    normalize_harness_display_name,
    sum_token_usage,
    unwrap_mcp_error_message,
    unwrap_tool_call,
    upsert_step,
    upsert_timeline_item,
)
from .mcp_bridge import extract_sources_from_tool_result, is_datahub_tool
from .subagents import _build_subagent_system_instructions

if TYPE_CHECKING:
    from .orchestrator import FinGPTHarnessOrchestrator

log = get_logger(__name__)


def _branch_matches(branch: dict[str, Any], branch_id: str) -> bool:
    clean = str(branch_id or "").strip()
    if not clean:
        return False
    return (
        str(branch.get("collab_branch_id") or "").strip() == clean
        or str(branch.get("subagent_id") or "").strip() == clean
    )


def resolve_branch_rerun_target(
    ledger: dict[str, Any],
    *,
    branch_id: str,
    turn_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any], int]:
    """Locate the target collaboration turn, branch entry, and branch index in the session ledger."""
    clean_branch = str(branch_id or "").strip()
    if not clean_branch:
        raise HarnessRuntimeError("请指定要重跑的章节分支 ID", "invalid_branch_id", 422)

    turns = [t for t in (ledger.get("turns") or []) if isinstance(t, dict)]
    clean_turn_id = str(turn_id or "").strip() or None

    if clean_turn_id is not None:
        target_turn = next((t for t in turns if t.get("turn_id") == clean_turn_id), None)
        if target_turn is None:
            raise HarnessRuntimeError(
                f"未找到目标研究轮次：{clean_turn_id}",
                "turn_not_found",
                404,
            )
        cm = target_turn.get("collaboration_meta")
        branches = cm.get("branches") if isinstance(cm, dict) else None
        if not isinstance(branches, list):
            raise HarnessRuntimeError(
                f"目标轮次中未找到子智能体分支：{clean_branch}",
                "branch_not_found",
                404,
            )
        for idx, br in enumerate(branches):
            if isinstance(br, dict) and _branch_matches(br, clean_branch):
                return target_turn, br, idx
        raise HarnessRuntimeError(
            f"目标轮次中未找到子智能体分支：{clean_branch}",
            "branch_not_found",
            404,
        )

    for candidate in reversed(turns):
        cm = candidate.get("collaboration_meta")
        branches = cm.get("branches") if isinstance(cm, dict) else None
        if not isinstance(branches, list):
            continue
        for idx, br in enumerate(branches):
            if isinstance(br, dict) and _branch_matches(br, clean_branch):
                return candidate, br, idx

    raise HarnessRuntimeError(
        f"当前会话中未找到子智能体分支：{clean_branch}",
        "branch_not_found",
        404,
    )


def _read_branch_summary_text(
    ws_root: Path,
    branch: dict[str, Any],
    *,
    max_chars: int = 8000,
) -> str:
    """Read a branch's persisted `summary.md` safely within workspace bounds, falling back to `summary_excerpt`."""
    candidates: list[str] = []
    summary_file = str(branch.get("summary_file") or "").strip()
    if summary_file:
        candidates.append(summary_file)
    artifact_dir = str(branch.get("artifact_dir") or "").strip().rstrip("/")
    if artifact_dir:
        fallback_rel = f"{artifact_dir}/summary.md"
        if fallback_rel not in candidates:
            candidates.append(fallback_rel)

    root_resolved = ws_root.resolve()
    for rel in candidates:
        try:
            abs_path = (ws_root / rel).resolve()
            if abs_path.is_relative_to(root_resolved) and abs_path.is_file():
                text = abs_path.read_text(encoding="utf-8", errors="replace").strip()
                if text:
                    return text[:max_chars]
        except OSError as exc:
            log.debug(
                "fingpt_branch_rerun_summary_read_skipped",
                rel_path=rel,
                error_type=type(exc).__name__,
            )
    return str(branch.get("summary_excerpt") or "").strip()[:max_chars]


def build_branch_rerun_prompt(
    *,
    branch: dict[str, Any],
    previous_summary: str,
    previous_error: str | None,
    instruction: str | None,
    sibling_branches: list[dict[str, Any]],
) -> str:
    """Assemble targeted single-chapter rerun prompt preserving original mission and sibling boundaries."""
    branch_id = str(branch.get("collab_branch_id") or "")
    title = str(branch.get("task_title") or branch.get("agent_label") or branch_id)
    role = str(branch.get("role") or title)
    artifact_dir = str(branch.get("artifact_dir") or f"artifacts/subagents/{branch_id}")
    original_task = str(branch.get("task_prompt") or "").strip()

    sections: list[str] = [
        f"【单章重跑任务（Single-Chapter Rerun）· 分支 `{branch_id}`】",
        f"- 负责章节：{title}（角色：{role}）",
        f"- 专属产物目录：`{artifact_dir}/`（请仅更新本章节目录内产物与 `{artifact_dir}/summary.md`，**严禁修改或覆盖其他兄弟章节目录的文件**）",
    ]
    if instruction and instruction.strip():
        sections.append(
            f"【用户本次单章重跑修订指令（最高优先级，请严格落实）】\n{instruction.strip()}"
        )
    if original_task:
        sections.append(f"【本章原始研究任务说明】\n{original_task[:6000]}")
    if previous_error:
        sections.append(f"【上一轮本章节失败原因（本次必须规避或补齐）】\n{previous_error[:1000]}")
    if previous_summary:
        sections.append(
            "【上一轮本章节已有结论摘要（供增量深化、纠偏或重写参考）】\n"
            f"{previous_summary[:3500]}"
        )
    if sibling_branches:
        sibling_lines = [
            f"- `{sb.get('collab_branch_id')}` · {sb.get('task_title') or sb.get('agent_label')}（状态：{sb.get('status') or 'completed'}，目录：`{sb.get('artifact_dir') or ''}` — 只读保护，请勿改动）"
            for sb in sibling_branches
        ]
        sections.append("【保留不变的兄弟章节清单（严禁重跑或改写）】\n" + "\n".join(sibling_lines))
    sections.append(
        "请独立完成本章节的重新取证、定量验算、图表/底稿更新与完整章节结论输出，供主智能体刷新终稿。"
    )
    return "\n\n".join(sections)


def build_rerun_synthesis_prompt(
    *,
    user_prompt: str,
    outline_chapters: list[str],
    synthesis_chapters: list[str],
    branches: list[dict[str, Any]],
    branch_texts: dict[str, str],
    rerun_branch_id: str,
    instruction: str | None,
    sources: list[dict[str, Any]],
    workspace_files: list[dict[str, Any]],
    as_of: str | None = None,
) -> str:
    """Build lead synthesis refresh prompt merging the updated chapter with all preserved sibling chapters."""
    sections: list[str] = [
        f"【单章重跑后的终稿刷新（Synthesis Refresh）· 已更新章节 `{rerun_branch_id}`】",
    ]
    if user_prompt:
        sections.append(f"## 原始研究问题\n{user_prompt[:3000]}")
    if outline_chapters:
        outline_text = "\n".join(f"{i + 1}. {c}" for i, c in enumerate(outline_chapters))
        sections.append(f"## 研究提纲\n{outline_text}")
    if instruction and instruction.strip():
        sections.append(
            f"## 本次单章重跑的用户修订要求（请确保终稿充分体现该修订）\n{instruction.strip()}"
        )
    if as_of:
        sections.append(f"## 历史研究时点（PIT as_of）\n{as_of}")

    chapter_blocks: list[str] = []
    failed_lines: list[str] = []
    for idx, br in enumerate(branches, start=1):
        bid = str(br.get("collab_branch_id") or "")
        title = str(br.get("task_title") or br.get("agent_label") or bid)
        tag = "【本次刚重跑更新】" if bid == rerun_branch_id else "【保留既有成果】"
        status = str(br.get("status") or "completed").lower()
        artifacts = [str(p) for p in (br.get("artifact_paths") or []) if p]
        art_line = "、".join(f"`{p}`" for p in artifacts) if artifacts else "无"
        if status == "completed":
            body = str(branch_texts.get(bid) or br.get("summary_excerpt") or "").strip()[:12000]
            chapter_blocks.append(
                f"### 章节 {idx}：`{bid}` · {title} {tag}\n"
                f"- 产出产物：{art_line}\n"
                f"- 章节结论：\n{body or '（详见落盘文件）'}"
            )
        else:
            err = str(br.get("error") or "执行失败或未完成")
            failed_lines.append(f"- `{bid}` · {title}（状态：{status}）：{err}")
            chapter_blocks.append(
                f"### 章节 {idx}：`{bid}` · {title} {tag}（未完成：{status}）\n"
                f"- 异常原因：{err}"
            )

    sections.append(
        "## 全部章节成果汇总（最新重跑章节 + 保留兄弟章节）\n\n" + "\n\n".join(chapter_blocks)
    )

    if failed_lines:
        sections.append(
            "## 仍处于失败/未完成状态的章节（必须在终稿中显式透明披露，严禁掩盖）\n"
            + "\n".join(failed_lines)
        )

    if synthesis_chapters:
        sections.append(
            "## 由总智能体亲自收口的综合/前瞻章节\n"
            + "\n".join(f"- {c}" for c in synthesis_chapters)
        )

    deduped = deduplicate_sources([s for s in sources if isinstance(s, dict)])
    if deduped:
        src_lines = [
            f"- [{s.get('id')}] {s.get('title')} ({s.get('source_kind')} · {s.get('provider') or ''})"
            for s in deduped[:60]
        ]
        sections.append("## 本会话累计权威来源索引\n" + "\n".join(src_lines))

    if workspace_files:
        flist = "\n".join(
            f"- `{f['path']}` ({f.get('size_bytes', 0)} bytes)" for f in workspace_files[:40]
        )
        sections.append("## 当前会话工作区全部文件\n" + flist)

    sections.append(
        "## 终稿刷新要求\n"
        f"请重点融合刚重跑更新的 `{rerun_branch_id}` 章节最新数据与结论，同时保持其余保留章节的核心实证与口径一致，"
        "输出结构完整、结论鲜明、文风统一的更新版完整深度研报。"
    )
    return "\n\n".join(sections)


def _build_rerun_synthesis_instructions(
    *,
    workspace_dir: Path,
    as_of: str | None,
    explicit_skills_block: str,
) -> str:
    as_of_clause = (
        f"\n- 历史研究时点约束（PIT as_of）：{as_of}，严禁使用晚于该日期的未来信息。"
        if as_of
        else ""
    )
    skills_clause = f"\n\n{explicit_skills_block.strip()}" if explicit_skills_block.strip() else ""
    return (
        "你是 Research Workbench FinGPT 的总研究智能体（Lead Synthesis Refresh），不是代码工程 Agent。\n"
        "- **身份与输出铁律（最高优先级）**：严禁读取宿主用户目录的全局编程规则文件，严禁使用三段式代码交付模板；"
        "请直接输出更新后的完整中文深度研报正文。\n"
        "- 本次任务是基于刚完成单章重跑的最新章节成果与全部保留不变的兄弟章节成果，刷新整篇综合研报。\n"
        "- 若新旧章节间出现口径差异，以最新重跑章节核验后的真实数据为准并同步修正结论与汇总表。\n"
        "- 若有未完成或失败的兄弟章节，必须在终稿中显式披露缺口，严禁伪造。\n"
        "- 正文使用行内简洁引用（如 `[S1]`）、内嵌交互活图（`![标题](artifacts/...)`）与产物链接；禁止在文末罗列裸 URL 清单或文件清单。\n"
        f"- 严守工作区隔离边界：仅限访问 `{workspace_dir}`。"
        f"{as_of_clause}"
        f"{skills_clause}"
    )


async def run_branch_rerun(
    orch: FinGPTHarnessOrchestrator,
    *,
    sid: str,
    target_turn_id: str,
    branch_id: str,
    branch_spec: dict[str, Any],
    lead_spec: dict[str, Any],
    instruction: str | None,
    refresh_synthesis: bool,
    effective_mode: str,
    effective_deep: bool,
    effective_as_of: str | None,
    explicit_skills_block: str,
) -> None:
    """Re-execute one chapter branch in-place, preserve siblings, and optionally refresh lead synthesis."""
    session_root = orch.store.directory(sid)
    ws = orch._workspace(sid)
    rerun_started = time.monotonic()
    rerun_nonce = uuid4().hex[:8]
    clean_instruction = str(instruction or "").strip() or None

    ledger = orch.ledgers.load(sid, session_root)
    target_turn, target_branch, _ = resolve_branch_rerun_target(
        ledger,
        branch_id=branch_id,
        turn_id=target_turn_id,
    )
    cm = target_turn["collaboration_meta"]
    branches: list[dict[str, Any]] = cm["branches"]
    canonical_branch_id = str(target_branch["collab_branch_id"])
    branch_title = str(
        target_branch.get("task_title") or target_branch.get("agent_label") or canonical_branch_id
    )
    branch_role = str(target_branch.get("role") or branch_title)
    read_only = bool(target_branch.get("read_only"))
    artifact_dir = (
        str(target_branch.get("artifact_dir") or "").strip()
        or f"artifacts/subagents/{canonical_branch_id}"
    )
    summary_file = str(target_branch.get("summary_file") or "").strip() or (
        "" if read_only else f"{artifact_dir}/summary.md"
    )
    branch_name = normalize_harness_display_name(branch_spec.get("name") or branch_spec["id"])
    lead_name = normalize_harness_display_name(lead_spec.get("name") or lead_spec["id"])
    branch_attr = {
        "collab_branch_id": canonical_branch_id,
        "agent_label": str(target_branch.get("agent_label") or branch_title),
        "harness_id": branch_spec["id"],
        "model_id": branch_spec["effective_model"],
    }
    lead_attr = {
        "agent_label": f"主底座汇总 · {lead_name}",
        "harness_id": lead_spec["id"],
        "model_id": lead_spec["effective_model"],
    }

    previous_summary = _read_branch_summary_text(ws.root, target_branch, max_chars=4000)
    previous_error = str(target_branch.get("error") or "").strip() or None
    sibling_branches = [
        copy.deepcopy(b)
        for b in branches
        if isinstance(b, dict) and str(b.get("collab_branch_id") or "") != canonical_branch_id
    ]

    # Locate original user prompt & existing assistant message for the target turn.
    user_prompt = ""
    previous_answer_text = ""
    for msg in ledger.get("messages", []):
        if not isinstance(msg, dict) or msg.get("turn_id") != target_turn_id:
            continue
        if msg.get("role") == "user" and not user_prompt:
            user_prompt = str(msg.get("text") or "").strip()
        elif msg.get("role") == "assistant":
            previous_answer_text = str(msg.get("text") or "")

    before_snap = ws.snapshot()
    summary_abs = (ws.root / summary_file) if summary_file else None
    summary_mtime_before = (
        summary_abs.stat().st_mtime_ns if summary_abs is not None and summary_abs.exists() else None
    )

    branch_mcp: Any = None
    lead_mcp: Any = None
    branch_usage = empty_token_usage()
    synth_usage = empty_token_usage()
    seen_step_ids: set[str] = set()
    cleared_answer_for_synthesis = False

    def _is_cancelled() -> bool:
        active_ref = orch._active_turns.get(sid)
        return bool(active_ref is not None and active_ref.cancel_requested)

    def _find_assistant_msg(cur_ledger: dict[str, Any]) -> dict[str, Any] | None:
        for m in reversed(cur_ledger.get("messages", [])):
            if (
                isinstance(m, dict)
                and m.get("role") == "assistant"
                and m.get("turn_id") == target_turn_id
            ):
                return m
        return None

    def _sync_ledger_and_publish_meta(cur_ledger: dict[str, Any]) -> None:
        target_turn["collaboration_meta"] = copy.deepcopy(cm)
        for t in cur_ledger.get("turns", []):
            if isinstance(t, dict) and t.get("turn_id") == target_turn_id:
                if t is not target_turn:
                    t.update(copy.deepcopy(target_turn))
                break
        amsg = _find_assistant_msg(cur_ledger)
        if amsg is not None:
            amsg["collaboration_meta"] = copy.deepcopy(cm)
        orch.ledgers.save(sid, session_root, cur_ledger)
        orch._publish(sid, "turn_meta", copy.deepcopy(target_turn))

    def _scan_branch_workspace_diff(
        cur_ledger: dict[str, Any],
        *,
        owner_attr: dict[str, Any],
        attribute_to_branch: bool,
    ) -> list[str]:
        nonlocal before_snap
        changed = ws.diff_since(before_snap)
        if not changed:
            return []
        before_snap = ws.snapshot()
        file_attrs = cur_ledger.setdefault("file_attributions", {})
        sibling_prefixes = [
            f"{str(sb.get('artifact_dir') or '').rstrip('/')}/"
            for sb in sibling_branches
            if str(sb.get("artifact_dir") or "").strip()
        ]
        target_prefix = f"{artifact_dir.rstrip('/')}/"
        updated_paths: list[str] = []
        for item in changed:
            rel = str(item.get("path") or "")
            if not rel:
                continue
            updated_paths.append(rel)
            is_sibling_file = any(rel.startswith(p) for p in sibling_prefixes)
            if attribute_to_branch and not is_sibling_file:
                file_attrs[rel] = copy.deepcopy(owner_attr)
                if rel not in target_branch["artifact_paths"]:
                    target_branch["artifact_paths"].append(rel)
                enriched = {**item, **owner_attr}
            elif rel.startswith(target_prefix):
                file_attrs[rel] = copy.deepcopy(branch_attr)
                if rel not in target_branch["artifact_paths"]:
                    target_branch["artifact_paths"].append(rel)
                enriched = {**item, **branch_attr}
            else:
                if not is_sibling_file:
                    file_attrs[rel] = copy.deepcopy(owner_attr)
                enriched = {**item, **owner_attr}
            orch._publish(sid, "workspace_file", enriched)
        cur_ledger["workspace_files"] = ws.list_files()
        return updated_paths

    try:
        # ------------------------------------------------------------------
        # Stage 1: Single-Chapter Subagent Re-execution
        # ------------------------------------------------------------------
        branch_started = time.monotonic()
        target_branch["status"] = "running"
        target_branch["current_action"] = "正在重新执行本章节…"
        target_branch["error"] = None
        target_branch["artifact_dir"] = artifact_dir
        if summary_file:
            target_branch["summary_file"] = summary_file
        target_branch.setdefault("artifact_paths", [])
        cm["stage"] = "workers"
        cm["rerun_branch_id"] = canonical_branch_id
        target_turn["status"] = "running"

        start_tl = upsert_timeline_item(
            ledger,
            item_id=f"tl-rerun-branch-{rerun_nonce}-{canonical_branch_id}",
            turn_id=target_turn_id,
            item_type="system_milestone",
            kind="collab_branch",
            status="running",
            summary=f"单章重跑开始：{branch_title}",
            detail=clean_instruction,
            **branch_attr,
        )
        _sync_ledger_and_publish_meta(ledger)
        orch._publish(
            sid,
            "collab_branch_started",
            {
                "turn_id": target_turn_id,
                "branch_id": canonical_branch_id,
                "collab_branch_id": canonical_branch_id,
                "stage": "workers",
                "rerun": True,
                "instruction": clean_instruction,
                "refresh_synthesis": bool(refresh_synthesis),
                "branch": copy.deepcopy(target_branch),
            },
        )
        orch._publish(
            sid,
            "collab_branch_status",
            {
                "turn_id": target_turn_id,
                "stage": "workers",
                "branch": copy.deepcopy(target_branch),
            },
        )
        orch._publish(sid, "timeline", copy.deepcopy(start_tl))

        if not read_only:
            (ws.root / artifact_dir).mkdir(parents=True, exist_ok=True)

        child_turn_id = f"{target_turn_id}-rerun-{canonical_branch_id}-{rerun_nonce}"
        branch_mcp = orch.mcp_bridge.prepare_turn_config(
            session_root=session_root,
            session_id=sid,
            turn_id=child_turn_id,
            harness_id=branch_spec["id"],
            as_of=effective_as_of,
            allow_subagents=False,
        )
        branch_sys = _build_subagent_system_instructions(
            workspace_dir=ws.root,
            branch_id=canonical_branch_id,
            title=branch_title,
            role=branch_role,
            artifact_dir=artifact_dir,
            as_of=effective_as_of,
            explicit_skills_block=explicit_skills_block,
            read_only=read_only,
            deep_research=effective_deep and not read_only,
        )
        branch_prompt = build_branch_rerun_prompt(
            branch=target_branch,
            previous_summary=previous_summary,
            previous_error=previous_error,
            instruction=clean_instruction,
            sibling_branches=sibling_branches,
        )
        branch_adapter, branch_fallback, _ = _make_adapter_for_spec(orch, branch_spec)
        active_ref = orch._active_turns.get(sid)
        if active_ref is not None:
            active_ref.register_adapter(branch_adapter)
            if branch_fallback is not None:
                active_ref.register_adapter(branch_fallback)

        branch_ctx = _build_adapter_ctx(
            orch,
            sid=sid,
            turn_id=child_turn_id,
            spec=branch_spec,
            mode="quick" if read_only else effective_mode,
            prompt=branch_prompt,
            system_instructions=branch_sys,
            workspace_dir=ws.root,
            mcp_config=branch_mcp,
        )

        local_chunks: list[str] = []
        local_final: str | None = None
        branch_err: str | None = None
        emitted_visible = False

        def _publish_branch_progress(cur_ledger: dict[str, Any]) -> None:
            _sync_ledger_and_publish_meta(cur_ledger)
            orch._publish(
                sid,
                "collab_branch_progress",
                {
                    "turn_id": target_turn_id,
                    "branch_id": canonical_branch_id,
                    "collab_branch_id": canonical_branch_id,
                    "stage": "workers",
                    "current_action": target_branch.get("current_action") or "",
                    "step_count": int(target_branch.get("step_count") or 0),
                    "branch": copy.deepcopy(target_branch),
                },
            )

        async def _drain_branch(cur_adapter: HarnessAdapter) -> None:
            nonlocal branch_usage, local_final, branch_err, emitted_visible
            async for ev in cur_adapter.stream_turn(branch_ctx):
                if _is_cancelled():
                    break
                kind = ev.kind
                data = ev.data or {}
                cur_ledger = orch.ledgers.load(sid, session_root)

                if kind in {"narration", "narration_delta"}:
                    txt = str(data.get("text") or "").strip()
                    if txt:
                        emitted_visible = True
                        raw_nid = str(data.get("id") or f"narration-{uuid4().hex[:6]}")
                        nid = f"tl-{canonical_branch_id}:rerun-{rerun_nonce}:{raw_nid}"
                        tl = upsert_timeline_item(
                            cur_ledger,
                            item_id=nid,
                            turn_id=target_turn_id,
                            item_type="narration",
                            kind="narration",
                            status="info",
                            summary=txt[:240],
                            detail=txt[:1600],
                            append_summary=(kind == "narration_delta"),
                            **branch_attr,
                        )
                        orch._publish(sid, "narration", copy.deepcopy(tl))
                        orch._publish(sid, "timeline", copy.deepcopy(tl))
                        next_action = txt.splitlines()[0].strip()[:80]
                        if next_action:
                            target_branch["current_action"] = next_action
                            _publish_branch_progress(cur_ledger)
                        else:
                            orch.ledgers.save(sid, session_root, cur_ledger)

                elif kind in {"thinking", "thinking_delta"}:
                    txt = str(data.get("text") or "").strip()
                    if txt:
                        emitted_visible = True
                        is_delta = kind == "thinking_delta"
                        raw_sid = str(data.get("id") or f"thinking-{child_turn_id}")
                        step_id = f"{canonical_branch_id}:rerun-{rerun_nonce}:{raw_sid}"
                        if step_id not in seen_step_ids:
                            seen_step_ids.add(step_id)
                            target_branch["step_count"] = (
                                int(target_branch.get("step_count") or 0) + 1
                            )
                        step = upsert_step(
                            cur_ledger,
                            step_id=step_id,
                            turn_id=target_turn_id,
                            kind="thinking",
                            title=str(data.get("title") or "推理思考"),
                            status=(
                                "running" if is_delta else str(data.get("status") or "completed")
                            ),
                            summary=txt[:4000],
                            **branch_attr,
                        )
                        tl = upsert_timeline_item(
                            cur_ledger,
                            item_id=f"tl-{step_id}",
                            turn_id=target_turn_id,
                            item_type="action",
                            kind="thinking",
                            status="running" if is_delta else "completed",
                            summary=txt[:240],
                            detail=txt[:1600],
                            append_summary=is_delta,
                            **branch_attr,
                        )
                        orch._publish(sid, "thinking", copy.deepcopy(step))
                        orch._publish(sid, "timeline", copy.deepcopy(tl))
                        target_branch["current_action"] = "正在推理分析…"
                        _publish_branch_progress(cur_ledger)

                elif kind == "tool_call":
                    emitted_visible = True
                    raw_tool = str(data.get("tool_name") or "tool")
                    inner_tool, inner_args = unwrap_tool_call(raw_tool, data.get("arguments"))
                    skill_id, skill_name = extract_skill_identity(inner_tool, inner_args, None)
                    if skill_id and not skill_name:
                        skill_name = orch._lookup_skill_name(skill_id)
                    raw_cid = str(data.get("call_id") or f"call-{uuid4().hex[:8]}")
                    cid = f"{canonical_branch_id}:rerun-{rerun_nonce}:{raw_cid}"
                    if cid not in seen_step_ids:
                        seen_step_ids.add(cid)
                        target_branch["step_count"] = int(target_branch.get("step_count") or 0) + 1
                    summary_label = format_tool_summary(
                        inner_tool,
                        inner_args,
                        skill_name=skill_name,
                        skill_id=skill_id,
                    )
                    step = upsert_step(
                        cur_ledger,
                        step_id=cid,
                        turn_id=target_turn_id,
                        kind="tool_call",
                        title=summary_label,
                        tool_name=inner_tool,
                        status="running",
                        arguments=inner_args,
                        **branch_attr,
                    )
                    tl = upsert_timeline_item(
                        cur_ledger,
                        item_id=f"tl-{cid}",
                        turn_id=target_turn_id,
                        item_type="action",
                        kind=classify_tool_timeline_kind(inner_tool),
                        status="running",
                        summary=summary_label,
                        tool_name=inner_tool,
                        inner_tool_name=inner_tool,
                        skill_id=skill_id,
                        skill_name=skill_name,
                        **branch_attr,
                    )
                    orch._publish(sid, "tool_call", copy.deepcopy(step))
                    orch._publish(sid, "timeline", copy.deepcopy(tl))
                    target_branch["current_action"] = format_subagent_live_action(
                        inner_tool, summary_label, done=False, failed=False
                    )
                    _publish_branch_progress(cur_ledger)

                elif kind == "tool_result":
                    emitted_visible = True
                    raw_tool = str(data.get("tool_name") or "tool")
                    inner_tool, inner_args = unwrap_tool_call(raw_tool, data.get("arguments"))
                    result_val = data.get("result")
                    skill_id, skill_name = extract_skill_identity(
                        inner_tool, inner_args, result_val
                    )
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
                            cur_ledger,
                            turn_id=target_turn_id,
                            tool_name=inner_tool,
                            arguments=inner_args,
                            result=result_val,
                        )
                        q_group = format_source_query_group(inner_tool, inner_args)
                        for src in extracted:
                            if q_group:
                                src["query_group"] = q_group
                            src.update(branch_attr)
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
                    clean_detail = (
                        unwrap_mcp_error_message(raw_summary) if is_failed else raw_summary
                    )
                    raw_cid = str(data.get("call_id") or f"call-{inner_tool}")
                    cid = f"{canonical_branch_id}:rerun-{rerun_nonce}:{raw_cid}"
                    if cid not in seen_step_ids:
                        seen_step_ids.add(cid)
                        target_branch["step_count"] = int(target_branch.get("step_count") or 0) + 1
                    summary_label = format_tool_summary(
                        inner_tool,
                        inner_args,
                        skill_name=skill_name,
                        skill_id=skill_id,
                    )
                    step = upsert_step(
                        cur_ledger,
                        step_id=cid,
                        turn_id=target_turn_id,
                        kind="tool_call",
                        title=summary_label,
                        tool_name=inner_tool,
                        status="failed" if is_failed else raw_status,
                        arguments=inner_args,
                        result_summary=clean_detail,
                        source_ids=[s["id"] for s in extracted],
                        duration_ms=data.get("duration_ms"),
                        **branch_attr,
                    )
                    tl = upsert_timeline_item(
                        cur_ledger,
                        item_id=f"tl-{cid}",
                        turn_id=target_turn_id,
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
                        **branch_attr,
                    )
                    if not is_datahub_tool(inner_tool):
                        _scan_branch_workspace_diff(
                            cur_ledger,
                            owner_attr=branch_attr,
                            attribute_to_branch=True,
                        )
                    orch._publish(sid, "tool_call", copy.deepcopy(step))
                    orch._publish(sid, "timeline", copy.deepcopy(tl))
                    target_branch["current_action"] = format_subagent_live_action(
                        inner_tool, summary_label, done=True, failed=is_failed
                    )
                    _publish_branch_progress(cur_ledger)

                elif kind == "source":
                    emitted_visible = True
                    src = append_source(
                        cur_ledger,
                        turn_id=target_turn_id,
                        source_kind=str(data.get("source_kind") or "web"),
                        title=str(data.get("title") or "参考来源"),
                        provider=str(data.get("provider") or ""),
                        dataset_id=data.get("dataset_id"),
                        as_of=data.get("as_of"),
                        url=data.get("url"),
                        accessed_at=data.get("accessed_at"),
                        excerpt=data.get("excerpt"),
                        **branch_attr,
                    )
                    orch.ledgers.save(sid, session_root, cur_ledger)
                    orch._publish(sid, "source", copy.deepcopy(src))

                elif kind == "workspace_file_hint":
                    _scan_branch_workspace_diff(
                        cur_ledger,
                        owner_attr=branch_attr,
                        attribute_to_branch=True,
                    )
                    orch.ledgers.save(sid, session_root, cur_ledger)

                elif kind == "answer_delta":
                    chunk = str(data.get("text") or "")
                    if chunk:
                        emitted_visible = True
                        local_chunks.append(chunk)

                elif kind in {"answer_final", "final_answer"}:
                    txt = str(data.get("text") or "").strip()
                    if txt:
                        emitted_visible = True
                        local_final = txt

                elif kind == "usage":
                    usage_payload = (
                        data.get("token_usage")
                        if isinstance(data.get("token_usage"), dict)
                        else data
                    )
                    branch_usage = merge_token_usage(branch_usage, usage_payload)

                elif kind == "error" and not _is_cancelled():
                    branch_err = str(
                        data.get("message") or data.get("code") or "单章子智能体执行异常"
                    )[:1000]

        try:
            try:
                await _drain_branch(branch_adapter)
            except AcpHandshakeError as exc:
                if (
                    isinstance(branch_adapter, AcpAdapter)
                    and branch_fallback is not None
                    and not emitted_visible
                ):
                    log.warning(
                        "fingpt_branch_rerun_acp_fallback",
                        session_id=sid,
                        turn_id=target_turn_id,
                        branch_id=canonical_branch_id,
                        reason=str(exc)[:300],
                    )
                    await _drain_branch(branch_fallback)
                else:
                    raise
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            branch_err = str(exc).strip()[:1000] or type(exc).__name__
            log.warning(
                "fingpt_branch_rerun_adapter_failed",
                session_id=sid,
                turn_id=target_turn_id,
                branch_id=canonical_branch_id,
                error_type=type(exc).__name__,
                error=branch_err,
            )
        finally:
            if branch_mcp is not None:
                branch_mcp.cleanup()
                branch_mcp = None

        if _is_cancelled():
            raise asyncio.CancelledError()

        branch_elapsed_ms = max(0, int((time.monotonic() - branch_started) * 1000))
        full_branch_text = (local_final or "".join(local_chunks)).strip()

        # Persist updated summary.md if branch produced text and did not overwrite summary.md itself.
        if not branch_err and not read_only and full_branch_text and summary_abs is not None:
            current_mtime = summary_abs.stat().st_mtime_ns if summary_abs.exists() else None
            if current_mtime is None or current_mtime == summary_mtime_before:
                summary_abs.parent.mkdir(parents=True, exist_ok=True)
                summary_abs.write_text(
                    f"# {branch_title}\n\n{full_branch_text}\n",
                    encoding="utf-8",
                )

        ledger = orch.ledgers.load(sid, session_root)
        _scan_branch_workspace_diff(
            ledger,
            owner_attr=branch_attr,
            attribute_to_branch=True,
        )

        # Ensure all files inside the rerun branch's artifact_dir are reflected in artifact_paths.
        target_prefix = f"{artifact_dir.rstrip('/')}/"
        for f_item in ledger.get("workspace_files") or []:
            rel = str(f_item.get("path") or "")
            if rel.startswith(target_prefix) and rel not in target_branch["artifact_paths"]:
                target_branch["artifact_paths"].append(rel)

        if not branch_err and not full_branch_text and not target_branch["artifact_paths"]:
            branch_err = "单章重跑提前结束且未产出结论或文件"

        target_branch["elapsed_ms"] = branch_elapsed_ms
        target_branch["usage"] = copy.deepcopy(branch_usage)
        target_branch["current_action"] = ""
        target_branch["rerun_count"] = int(target_branch.get("rerun_count") or 0) + 1

        if branch_err:
            target_branch["status"] = "failed"
            target_branch["error"] = branch_err
            cm["stage"] = "failed"
            cm["failed_branches"] = [
                str(b.get("collab_branch_id"))
                for b in branches
                if isinstance(b, dict) and b.get("status") != "completed"
            ]
            target_turn["status"] = "failed"
            target_turn["error"] = branch_err
            fail_tl = upsert_timeline_item(
                ledger,
                item_id=f"tl-rerun-branch-{rerun_nonce}-{canonical_branch_id}",
                turn_id=target_turn_id,
                item_type="system_milestone",
                kind="collab_branch",
                status="failed",
                summary=f"单章重跑失败：{branch_title} — {branch_err[:160]}",
                detail=branch_err,
                duration_ms=branch_elapsed_ms,
                **branch_attr,
            )
            _sync_ledger_and_publish_meta(ledger)
            row = orch.store.session(sid)
            row["status"] = "failed"
            row["updated_at"] = time.time()
            orch.store.save()

            orch._publish(
                sid,
                "collab_branch_failed",
                {
                    "turn_id": target_turn_id,
                    "branch_id": canonical_branch_id,
                    "collab_branch_id": canonical_branch_id,
                    "stage": "workers",
                    "status": "failed",
                    "error": branch_err,
                    "elapsed_ms": branch_elapsed_ms,
                    "branch": copy.deepcopy(target_branch),
                },
            )
            orch._publish(
                sid,
                "collab_branch_status",
                {
                    "turn_id": target_turn_id,
                    "stage": "workers",
                    "branch": copy.deepcopy(target_branch),
                },
            )
            orch._publish(sid, "timeline", copy.deepcopy(fail_tl))
            orch._publish(sid, "error", {"turn_id": target_turn_id, "message": branch_err})
            orch._publish_snapshot(sid)
            end_payload: dict[str, Any] = {
                "session_id": sid,
                "turn_id": target_turn_id,
                "branch_id": canonical_branch_id,
                "status": "failed",
                "error": branch_err,
                "turn_meta": copy.deepcopy(target_turn),
            }
            orch._publish(sid, "turn_end", copy.deepcopy(end_payload))
            orch._publish(sid, "done", copy.deepcopy(end_payload))
            log.warning(
                "fingpt_branch_rerun_failed",
                session_id=sid,
                turn_id=target_turn_id,
                branch_id=canonical_branch_id,
                elapsed_ms=branch_elapsed_ms,
                error=branch_err,
            )
            return

        # Branch succeeded!
        target_branch["status"] = "completed"
        target_branch["error"] = None
        target_branch["summary_excerpt"] = (
            full_branch_text[:1200]
            if full_branch_text
            else "已完成本章重跑产物沉淀（详见工作区文件）"
        )
        target_branch["summary_truncated"] = len(full_branch_text) > 1200
        cm["failed_branches"] = [
            str(b.get("collab_branch_id"))
            for b in branches
            if isinstance(b, dict) and b.get("status") != "completed"
        ]

        done_branch_tl = upsert_timeline_item(
            ledger,
            item_id=f"tl-rerun-branch-{rerun_nonce}-{canonical_branch_id}",
            turn_id=target_turn_id,
            item_type="system_milestone",
            kind="collab_branch",
            status="completed",
            summary=f"单章重跑完成：{branch_title}",
            detail=target_branch["summary_excerpt"][:400],
            duration_ms=branch_elapsed_ms,
            **branch_attr,
        )
        _sync_ledger_and_publish_meta(ledger)
        orch._publish(
            sid,
            "collab_branch_completed",
            {
                "turn_id": target_turn_id,
                "branch_id": canonical_branch_id,
                "collab_branch_id": canonical_branch_id,
                "stage": "workers",
                "status": "completed",
                "elapsed_ms": branch_elapsed_ms,
                "branch": copy.deepcopy(target_branch),
            },
        )
        orch._publish(
            sid,
            "collab_branch_status",
            {
                "turn_id": target_turn_id,
                "stage": "workers",
                "branch": copy.deepcopy(target_branch),
            },
        )
        orch._publish(sid, "timeline", copy.deepcopy(done_branch_tl))
        log.info(
            "fingpt_branch_rerun_branch_completed",
            session_id=sid,
            turn_id=target_turn_id,
            branch_id=canonical_branch_id,
            harness_name=branch_name,
            elapsed_ms=branch_elapsed_ms,
            artifacts=len(target_branch["artifact_paths"]),
        )

        # If caller opted out of synthesis refresh, settle immediately without touching final report!
        if not refresh_synthesis:
            total_elapsed_ms = max(0, int((time.monotonic() - rerun_started) * 1000))
            cm["stage"] = "completed"
            target_turn["status"] = "completed"
            target_turn["token_usage"] = sum_token_usage(
                target_turn.get("token_usage"),
                branch_usage,
            )
            ledger = orch.ledgers.load(sid, session_root)
            ledger["sources"] = deduplicate_sources(ledger.get("sources") or [])
            _sync_ledger_and_publish_meta(ledger)
            row = orch.store.session(sid)
            row["status"] = "completed"
            row["updated_at"] = time.time()
            orch.store.save()

            orch._publish_snapshot(sid)
            end_payload = {
                "session_id": sid,
                "turn_id": target_turn_id,
                "branch_id": canonical_branch_id,
                "refresh_synthesis": False,
                "status": "completed",
                "duration_ms": total_elapsed_ms,
                "token_usage": copy.deepcopy(target_turn["token_usage"]),
                "turn_meta": copy.deepcopy(target_turn),
            }
            orch._publish(sid, "turn_end", copy.deepcopy(end_payload))
            orch._publish(sid, "done", copy.deepcopy(end_payload))
            return

        # ------------------------------------------------------------------
        # Stage 2: Lead Synthesis Refresh over Updated + Preserved Chapters
        # ------------------------------------------------------------------
        synth_started = time.monotonic()
        cm["stage"] = "synthesis"
        cm["synthesis_status"] = "running"
        lead_state = cm.setdefault(
            "lead",
            {
                "harness_id": lead_spec["id"],
                "harness_name": lead_name,
                "model_id": lead_spec["effective_model"],
                "status": "running",
                "elapsed_ms": None,
                "usage": empty_token_usage(),
            },
        )
        lead_state["status"] = "running"

        ledger = orch.ledgers.load(sid, session_root)
        amsg = _find_assistant_msg(ledger)
        if amsg is not None:
            amsg["text"] = ""
            amsg["streaming"] = True
            cleared_answer_for_synthesis = True

        synth_start_tl = upsert_timeline_item(
            ledger,
            item_id=f"tl-rerun-synth-{rerun_nonce}",
            turn_id=target_turn_id,
            item_type="system_milestone",
            kind="collab_synthesis",
            status="running",
            summary=f"{lead_name} 正在基于更新后的「{branch_title}」刷新综合研报",
            **lead_attr,
        )
        _sync_ledger_and_publish_meta(ledger)
        orch._publish(
            sid,
            "collab_synthesis",
            {
                "turn_id": target_turn_id,
                "branch_id": canonical_branch_id,
                "rerun_branch_id": canonical_branch_id,
                "stage": "synthesis",
                "status": "running",
                "reset_answer": True,
                "failed_branches": list(cm.get("failed_branches") or []),
            },
        )
        orch._publish(sid, "timeline", copy.deepcopy(synth_start_tl))

        # Assemble branch texts: fresh output for target branch + preserved disk/excerpt summaries for siblings.
        branch_texts: dict[str, str] = {}
        for br in branches:
            bid = str(br.get("collab_branch_id") or "")
            if bid == canonical_branch_id:
                branch_texts[bid] = full_branch_text or _read_branch_summary_text(ws.root, br)
            else:
                branch_texts[bid] = _read_branch_summary_text(ws.root, br)

        lead_mcp = orch.mcp_bridge.prepare_turn_config(
            session_root=session_root,
            session_id=sid,
            turn_id=f"{target_turn_id}-rerun-synth-{rerun_nonce}",
            harness_id=lead_spec["id"],
            as_of=effective_as_of,
            allow_subagents=False,
        )
        synth_prompt = build_rerun_synthesis_prompt(
            user_prompt=user_prompt,
            outline_chapters=list(cm.get("outline_chapters") or []),
            synthesis_chapters=list(cm.get("synthesis_chapters") or []),
            branches=branches,
            branch_texts=branch_texts,
            rerun_branch_id=canonical_branch_id,
            instruction=clean_instruction,
            sources=ledger.get("sources", []),
            workspace_files=ws.list_files(),
            as_of=effective_as_of,
        )
        synth_sys = _build_rerun_synthesis_instructions(
            workspace_dir=ws.root,
            as_of=effective_as_of,
            explicit_skills_block=explicit_skills_block,
        )

        lead_adapter, lead_fallback, _ = _make_adapter_for_spec(orch, lead_spec)
        active_ref = orch._active_turns.get(sid)
        if active_ref is not None:
            active_ref.register_adapter(lead_adapter)
            if lead_fallback is not None:
                active_ref.register_adapter(lead_fallback)

        synth_ctx = _build_adapter_ctx(
            orch,
            sid=sid,
            turn_id=f"{target_turn_id}-rerun-synth-{rerun_nonce}",
            spec=lead_spec,
            mode=effective_mode,
            prompt=synth_prompt,
            system_instructions=synth_sys,
            workspace_dir=ws.root,
            mcp_config=lead_mcp,
        )

        synth_chunks: list[str] = []
        synth_final: str | None = None
        emitted_synth = False
        last_delta_save = 0.0

        async def _drain_synth(cur_adapter: HarnessAdapter) -> None:
            nonlocal synth_usage, synth_final, emitted_synth, last_delta_save
            async for ev in cur_adapter.stream_turn(synth_ctx):
                if _is_cancelled():
                    break
                kind = ev.kind
                data = ev.data or {}

                if kind == "answer_delta":
                    chunk = str(data.get("text") or "")
                    if chunk:
                        emitted_synth = True
                        synth_chunks.append(chunk)
                        orch._publish(sid, "delta", {"turn_id": target_turn_id, "text": chunk})
                        now_mono = time.monotonic()
                        if now_mono - last_delta_save >= 0.3:
                            last_delta_save = now_mono
                            cur_ledger = orch.ledgers.load(sid, session_root)
                            msg = _find_assistant_msg(cur_ledger)
                            if msg is not None:
                                msg["text"] = "".join(synth_chunks)
                                msg["streaming"] = True
                            orch.ledgers.save(sid, session_root, cur_ledger)
                    continue

                cur_ledger = orch.ledgers.load(sid, session_root)

                if kind in {"answer_final", "final_answer"}:
                    txt = str(data.get("text") or "").strip()
                    if txt:
                        emitted_synth = True
                        synth_final = txt
                        msg = _find_assistant_msg(cur_ledger)
                        if msg is not None:
                            msg["text"] = txt
                        orch.ledgers.save(sid, session_root, cur_ledger)
                        if not synth_chunks:
                            orch._publish(sid, "delta", {"turn_id": target_turn_id, "text": txt})

                elif kind in {"narration", "narration_delta"}:
                    txt = str(data.get("text") or "").strip()
                    if txt:
                        emitted_synth = True
                        raw_nid = str(data.get("id") or f"narration-{uuid4().hex[:6]}")
                        tl = upsert_timeline_item(
                            cur_ledger,
                            item_id=f"tl-rerun-synth-{rerun_nonce}:{raw_nid}",
                            turn_id=target_turn_id,
                            item_type="narration",
                            kind="narration",
                            status="info",
                            summary=txt[:240],
                            detail=txt[:1600],
                            append_summary=(kind == "narration_delta"),
                            **lead_attr,
                        )
                        orch.ledgers.save(sid, session_root, cur_ledger)
                        orch._publish(sid, "narration", copy.deepcopy(tl))
                        orch._publish(sid, "timeline", copy.deepcopy(tl))

                elif kind in {"thinking", "thinking_delta"}:
                    txt = str(data.get("text") or "").strip()
                    if txt:
                        emitted_synth = True
                        is_delta = kind == "thinking_delta"
                        raw_sid = str(data.get("id") or f"think-{rerun_nonce}")
                        step_id = f"rerun-synth-{rerun_nonce}:{raw_sid}"
                        step = upsert_step(
                            cur_ledger,
                            step_id=step_id,
                            turn_id=target_turn_id,
                            kind="thinking",
                            title="总智能体终稿刷新思考",
                            status=(
                                "running" if is_delta else str(data.get("status") or "completed")
                            ),
                            summary=txt[:4000],
                            **lead_attr,
                        )
                        tl = upsert_timeline_item(
                            cur_ledger,
                            item_id=f"tl-{step_id}",
                            turn_id=target_turn_id,
                            item_type="action",
                            kind="thinking",
                            status="running" if is_delta else "completed",
                            summary=txt[:240],
                            detail=txt[:1600],
                            append_summary=is_delta,
                            **lead_attr,
                        )
                        orch.ledgers.save(sid, session_root, cur_ledger)
                        orch._publish(sid, "thinking", copy.deepcopy(step))
                        orch._publish(sid, "timeline", copy.deepcopy(tl))

                elif kind == "tool_call":
                    emitted_synth = True
                    raw_tool = str(data.get("tool_name") or "tool")
                    inner_tool, inner_args = unwrap_tool_call(raw_tool, data.get("arguments"))
                    raw_cid = str(data.get("call_id") or f"call-{uuid4().hex[:8]}")
                    cid = f"rerun-synth-{rerun_nonce}:{raw_cid}"
                    summary_label = format_tool_summary(inner_tool, inner_args)
                    step = upsert_step(
                        cur_ledger,
                        step_id=cid,
                        turn_id=target_turn_id,
                        kind="tool_call",
                        title=summary_label,
                        tool_name=inner_tool,
                        status="running",
                        arguments=inner_args,
                        **lead_attr,
                    )
                    tl = upsert_timeline_item(
                        cur_ledger,
                        item_id=f"tl-{cid}",
                        turn_id=target_turn_id,
                        item_type="action",
                        kind=classify_tool_timeline_kind(inner_tool),
                        status="running",
                        summary=summary_label,
                        tool_name=inner_tool,
                        inner_tool_name=inner_tool,
                        **lead_attr,
                    )
                    orch.ledgers.save(sid, session_root, cur_ledger)
                    orch._publish(sid, "tool_call", copy.deepcopy(step))
                    orch._publish(sid, "timeline", copy.deepcopy(tl))

                elif kind == "tool_result":
                    emitted_synth = True
                    raw_tool = str(data.get("tool_name") or "tool")
                    inner_tool, inner_args = unwrap_tool_call(raw_tool, data.get("arguments"))
                    result_val = data.get("result")
                    raw_status = str(data.get("status") or "completed").lower()
                    is_failed = raw_status == "failed" or bool(data.get("error"))
                    extracted: list[dict[str, Any]] = []
                    if not is_failed and not is_meta_discovery_tool(inner_tool):
                        extracted = extract_sources_from_tool_result(
                            cur_ledger,
                            turn_id=target_turn_id,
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
                        else str(result_val or "")[:1200]
                    )
                    clean_detail = (
                        unwrap_mcp_error_message(raw_summary) if is_failed else raw_summary
                    )
                    raw_cid = str(data.get("call_id") or f"call-{inner_tool}")
                    cid = f"rerun-synth-{rerun_nonce}:{raw_cid}"
                    summary_label = format_tool_summary(inner_tool, inner_args)
                    step = upsert_step(
                        cur_ledger,
                        step_id=cid,
                        turn_id=target_turn_id,
                        kind="tool_call",
                        title=summary_label,
                        tool_name=inner_tool,
                        status="failed" if is_failed else raw_status,
                        arguments=inner_args,
                        result_summary=clean_detail,
                        source_ids=[s["id"] for s in extracted],
                        duration_ms=data.get("duration_ms"),
                        **lead_attr,
                    )
                    tl = upsert_timeline_item(
                        cur_ledger,
                        item_id=f"tl-{cid}",
                        turn_id=target_turn_id,
                        item_type="action",
                        kind=classify_tool_timeline_kind(inner_tool),
                        status="failed" if is_failed else "completed",
                        summary=summary_label,
                        detail=clean_detail or None,
                        tool_name=inner_tool,
                        inner_tool_name=inner_tool,
                        duration_ms=data.get("duration_ms"),
                        **lead_attr,
                    )
                    if not is_datahub_tool(inner_tool):
                        _scan_branch_workspace_diff(
                            cur_ledger,
                            owner_attr=lead_attr,
                            attribute_to_branch=False,
                        )
                    orch.ledgers.save(sid, session_root, cur_ledger)
                    orch._publish(sid, "tool_call", copy.deepcopy(step))
                    orch._publish(sid, "timeline", copy.deepcopy(tl))

                elif kind == "usage":
                    usage_payload = (
                        data.get("token_usage")
                        if isinstance(data.get("token_usage"), dict)
                        else data
                    )
                    synth_usage = merge_token_usage(synth_usage, usage_payload)

                elif kind == "error":
                    raise RuntimeError(
                        str(data.get("message") or data.get("code") or "终稿刷新汇总失败")
                    )

        try:
            await _drain_synth(lead_adapter)
        except AcpHandshakeError as exc:
            if (
                isinstance(lead_adapter, AcpAdapter)
                and lead_fallback is not None
                and not emitted_synth
            ):
                log.warning(
                    "fingpt_branch_rerun_synth_acp_fallback",
                    session_id=sid,
                    turn_id=target_turn_id,
                    reason=str(exc)[:300],
                )
                await _drain_synth(lead_fallback)
            else:
                raise

        if _is_cancelled():
            raise asyncio.CancelledError()

        synth_elapsed_ms = max(0, int((time.monotonic() - synth_started) * 1000))
        total_elapsed_ms = max(0, int((time.monotonic() - rerun_started) * 1000))
        final_text = (synth_final or "".join(synth_chunks)).strip()

        failed_branch_dicts = [
            copy.deepcopy(b)
            for b in branches
            if isinstance(b, dict) and b.get("status") == "failed"
        ]
        if final_text and failed_branch_dicts:
            final_text = ensure_failed_branch_disclosure(final_text, failed_branch_dicts)

        ledger = orch.ledgers.load(sid, session_root)
        ledger["sources"] = deduplicate_sources(ledger.get("sources") or [])
        if final_text:
            final_text = align_report_citations(final_text, ledger.get("sources") or [])
        elif previous_answer_text:
            final_text = previous_answer_text

        _scan_branch_workspace_diff(
            ledger,
            owner_attr=lead_attr,
            attribute_to_branch=False,
        )

        cm["stage"] = "completed"
        cm["synthesis_status"] = "completed"
        lead_state["status"] = "completed"
        lead_state["elapsed_ms"] = synth_elapsed_ms
        lead_state["usage"] = copy.deepcopy(synth_usage)

        combined_usage = sum_token_usage(
            target_turn.get("token_usage"),
            branch_usage,
            synth_usage,
        )
        target_turn["status"] = "completed"
        target_turn["error"] = None
        target_turn["token_usage"] = copy.deepcopy(combined_usage)
        target_turn["collaboration_meta"] = copy.deepcopy(cm)

        amsg = _find_assistant_msg(ledger)
        if amsg is not None:
            amsg["text"] = final_text
            amsg["streaming"] = False
            amsg["collaboration_meta"] = copy.deepcopy(cm)

        synth_done_tl = upsert_timeline_item(
            ledger,
            item_id=f"tl-rerun-synth-{rerun_nonce}",
            turn_id=target_turn_id,
            item_type="system_milestone",
            kind="collab_synthesis",
            status="completed",
            summary=f"{lead_name} 已完成终稿刷新（已融入重跑章节「{branch_title}」）",
            duration_ms=synth_elapsed_ms,
            **lead_attr,
        )
        _sync_ledger_and_publish_meta(ledger)
        row = orch.store.session(sid)
        row["status"] = "completed"
        row["updated_at"] = time.time()
        orch.store.save()

        orch._publish(
            sid,
            "collab_synthesis",
            {
                "turn_id": target_turn_id,
                "branch_id": canonical_branch_id,
                "rerun_branch_id": canonical_branch_id,
                "stage": "synthesis",
                "status": "completed",
                "failed_branches": list(cm.get("failed_branches") or []),
                "lead_elapsed_ms": synth_elapsed_ms,
                "lead_usage": copy.deepcopy(synth_usage),
            },
        )
        orch._publish(sid, "timeline", copy.deepcopy(synth_done_tl))
        orch._publish_snapshot(sid)
        end_payload = {
            "session_id": sid,
            "turn_id": target_turn_id,
            "branch_id": canonical_branch_id,
            "refresh_synthesis": True,
            "status": "completed",
            "text": final_text,
            "duration_ms": total_elapsed_ms,
            "token_usage": copy.deepcopy(combined_usage),
            "turn_meta": copy.deepcopy(target_turn),
        }
        orch._publish(sid, "turn_end", copy.deepcopy(end_payload))
        orch._publish(sid, "done", copy.deepcopy(end_payload))
        log.info(
            "fingpt_branch_rerun_completed",
            session_id=sid,
            turn_id=target_turn_id,
            branch_id=canonical_branch_id,
            refresh_synthesis=True,
            duration_ms=total_elapsed_ms,
        )

    except asyncio.CancelledError:
        total_elapsed_ms = max(0, int((time.monotonic() - rerun_started) * 1000))
        if target_branch.get("status") == "running":
            target_branch["status"] = "cancelled"
            target_branch["current_action"] = ""
            target_branch["error"] = "单章重跑已取消"
        cm["stage"] = "cancelled"
        if refresh_synthesis and cm.get("synthesis_status") == "running":
            cm["synthesis_status"] = "cancelled"
        target_turn["status"] = "stopped"
        ledger = orch.ledgers.load(sid, session_root)
        amsg = _find_assistant_msg(ledger)
        if amsg is not None:
            if cleared_answer_for_synthesis and not str(amsg.get("text") or "").strip():
                amsg["text"] = previous_answer_text
            amsg["streaming"] = False
        _sync_ledger_and_publish_meta(ledger)
        row = orch.store.session(sid)
        row["status"] = "stopped"
        row["updated_at"] = time.time()
        orch.store.save()
        orch._publish_snapshot(sid)
        end_payload = {
            "session_id": sid,
            "turn_id": target_turn_id,
            "branch_id": canonical_branch_id,
            "status": "stopped",
            "duration_ms": total_elapsed_ms,
            "turn_meta": copy.deepcopy(target_turn),
        }
        orch._publish(sid, "turn_end", copy.deepcopy(end_payload))
        orch._publish(sid, "done", copy.deepcopy(end_payload))
        log.info(
            "fingpt_branch_rerun_cancelled",
            session_id=sid,
            turn_id=target_turn_id,
            branch_id=canonical_branch_id,
        )
        raise

    except Exception as exc:  # noqa: BLE001
        err_msg = str(exc).strip()[:400] or type(exc).__name__
        total_elapsed_ms = max(0, int((time.monotonic() - rerun_started) * 1000))
        cm["stage"] = "failed"
        cm["synthesis_status"] = "failed"
        if isinstance(cm.get("lead"), dict):
            cm["lead"]["status"] = "failed"
        target_turn["status"] = "failed"
        target_turn["error"] = err_msg
        ledger = orch.ledgers.load(sid, session_root)
        amsg = _find_assistant_msg(ledger)
        if amsg is not None:
            if cleared_answer_for_synthesis and not str(amsg.get("text") or "").strip():
                amsg["text"] = previous_answer_text
            amsg["streaming"] = False
        _sync_ledger_and_publish_meta(ledger)
        row = orch.store.session(sid)
        row["status"] = "failed"
        row["updated_at"] = time.time()
        orch.store.save()
        orch._publish(sid, "error", {"turn_id": target_turn_id, "message": err_msg})
        orch._publish_snapshot(sid)
        end_payload = {
            "session_id": sid,
            "turn_id": target_turn_id,
            "branch_id": canonical_branch_id,
            "status": "failed",
            "error": err_msg,
            "duration_ms": total_elapsed_ms,
            "turn_meta": copy.deepcopy(target_turn),
        }
        orch._publish(sid, "turn_end", copy.deepcopy(end_payload))
        orch._publish(sid, "done", copy.deepcopy(end_payload))
        log.error(
            "fingpt_branch_rerun_synth_failed",
            session_id=sid,
            turn_id=target_turn_id,
            branch_id=canonical_branch_id,
            error=err_msg,
        )

    finally:
        if branch_mcp is not None:
            branch_mcp.cleanup()
        if lead_mcp is not None:
            lead_mcp.cleanup()
        orch._active_turns.pop(sid, None)
