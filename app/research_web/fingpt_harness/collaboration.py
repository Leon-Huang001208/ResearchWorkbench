"""Agent-Mode Explicit Multi-Harness Collaboration (3-Stage Lead Plan -> Parallel Workers -> Lead Synthesis)."""

from __future__ import annotations

import asyncio
import copy
import json
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from core.observability import get_logger

from .adapters import AcpAdapter, AcpHandshakeError, AdapterContext, HarnessAdapter
from .citations import (
    build_authoritative_source_ledger_block,
    build_citation_discipline_rule,
    reconcile_report_citations,
)
from .events import (
    HarnessRuntimeError,
    append_source,
    classify_tool_timeline_kind,
    empty_token_usage,
    extract_skill_identity,
    format_source_query_group,
    format_tool_summary,
    is_meta_discovery_tool,
    merge_token_usage,
    normalize_harness_display_name,
    normalize_plan_items,
    sum_token_usage,
    unwrap_mcp_error_message,
    unwrap_tool_call,
    upsert_step,
    upsert_timeline_item,
)
from .mcp_bridge import extract_sources_from_tool_result, is_datahub_tool
from .workspace import mode_permission_policy

if TYPE_CHECKING:
    from .orchestrator import FinGPTHarnessOrchestrator

log = get_logger(__name__)

MAX_COLLAB_WORKERS = 2
MIN_COLLAB_WORKERS = 1

_DEFAULT_ROLES_ONE: tuple[tuple[str, str, str], ...] = (
    (
        "定量核验与反方交叉分析",
        "核心财务/估值定量验算与反方风险深挖",
        "围绕研究问题独立执行财务与估值数据拉取、Python 验算与可比分析，同时排查关键假设漏洞与下行风险，产出可复用的底稿数据与结构化分支结论。",
    ),
)

_DEFAULT_ROLES_TWO: tuple[tuple[str, str, str], ...] = (
    (
        "财务数据与量化验算",
        "财务质量、估值倍数与定量模型验算",
        "重点调用工作台 DataHub / PIT 工具获取最新行情、财报与估值指标，在分支产物目录编写 Python 验算脚本与 CSV/图表底稿，核对核心财务与估值数据。",
    ),
    (
        "行业格局与反方风险",
        "产业链景气度、竞争格局与红队风险评估",
        "重点核查行业供需格局、竞争壁垒、政策/催化事件与卖方/知识库研报，同时以买方风控视角梳理关键反方质疑与证伪触发条件。",
    ),
)

_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)


def _slugify_branch_token(raw: str, fallback: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", str(raw or "").strip().lower()).strip("-")
    cleaned = cleaned.removeprefix("builtin-").removeprefix("external-")
    return cleaned[:24] or fallback


def validate_collaboration_config(
    collaboration: dict[str, Any] | None,
    *,
    effective_mode: str = "quick",
    resolve_harness_spec: Callable[..., dict[str, Any]],
) -> list[dict[str, Any]] | None:
    """Strictly validate explicit multi-harness collaboration config; allowed whenever explicitly opted in."""
    _ = effective_mode
    if not isinstance(collaboration, dict) or not collaboration.get("enabled"):
        return None

    raw_workers = collaboration.get("workers")
    if not isinstance(raw_workers, list) or not (
        MIN_COLLAB_WORKERS <= len(raw_workers) <= MAX_COLLAB_WORKERS
    ):
        raise HarnessRuntimeError(
            f"多底座协同须显式选择 {MIN_COLLAB_WORKERS} 至 {MAX_COLLAB_WORKERS} 个已就绪的外置协作者底座",
            "invalid_collaboration_workers",
            422,
        )

    resolved_workers: list[dict[str, Any]] = []
    for idx, entry in enumerate(raw_workers):
        if not isinstance(entry, dict):
            raise HarnessRuntimeError(
                f"第 {idx + 1} 个协作者配置格式无效",
                "invalid_collaboration_workers",
                422,
            )
        hid = str(entry.get("harness_id") or "").strip()
        spec = resolve_harness_spec(
            hid,
            model=entry.get("model"),
            reasoning_effort=entry.get("reasoning_effort"),
            require_ready=True,
        )
        resolved_workers.append(
            {
                "spec": spec,
                "role": str(entry.get("role") or "").strip()[:120],
            }
        )
    return resolved_workers


def build_initial_collaboration_meta(
    lead_spec: dict[str, Any],
    resolved_workers: list[dict[str, Any]],
) -> dict[str, Any]:
    """Create initial Contract-B `collaboration_meta` structure with deterministic slug-safe branch IDs."""
    lead_name = normalize_harness_display_name(lead_spec.get("name") or lead_spec["id"])
    defaults = _DEFAULT_ROLES_ONE if len(resolved_workers) == 1 else _DEFAULT_ROLES_TWO

    branches: list[dict[str, Any]] = []
    for idx, item in enumerate(resolved_workers):
        spec = item["spec"]
        worker_name = normalize_harness_display_name(spec.get("name") or spec["id"])
        default_role, default_title, default_prompt = defaults[min(idx, len(defaults) - 1)]
        role_label = item["role"] or default_role
        slug = _slugify_branch_token(spec["id"], f"worker{idx + 1}")
        branch_id = f"branch-{idx + 1}-{slug}"
        branches.append(
            {
                "collab_branch_id": branch_id,
                "agent_label": f"{role_label} · {worker_name}",
                "role": role_label,
                "task_title": default_title,
                "task_prompt": default_prompt,
                "harness_id": spec["id"],
                "harness_name": worker_name,
                "model_id": spec["effective_model"],
                "status": "pending",
                "elapsed_ms": None,
                "usage": empty_token_usage(),
                "error": None,
                "artifact_dir": f"artifacts/collab/{branch_id}",
                "artifact_paths": [],
                "summary_excerpt": "",
            }
        )

    return {
        "enabled": True,
        "stage": "plan",
        "lead": {
            "harness_id": lead_spec["id"],
            "harness_name": lead_name,
            "model_id": lead_spec["effective_model"],
            "status": "running",
            "elapsed_ms": None,
            "usage": empty_token_usage(),
        },
        "branches": branches,
    }


def _try_parse_json_object(raw: str) -> dict[str, Any] | None:
    text = str(raw or "").strip()
    if not text:
        return None
    for match in _FENCED_JSON_RE.finditer(text):
        candidate = match.group(1).strip()
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            continue

    # Direct JSON parse
    if text.startswith("{") and text.endswith("}"):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            pass

    # Balanced brace scan fallback
    start = text.find("{")
    while start != -1:
        depth = 0
        in_str = False
        escaped = False
        for pos in range(start, len(text)):
            ch = text[pos]
            if in_str:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    snippet = text[start : pos + 1]
                    try:
                        parsed = json.loads(snippet)
                        if isinstance(parsed, dict):
                            return parsed
                    except ValueError:
                        break
                    break
        start = text.find("{", start + 1)
    return None


def apply_lead_plan_to_branches(
    plan_text: str,
    branches: list[dict[str, Any]],
    user_prompt: str,
) -> tuple[str, bool]:
    """Parse Lead's structured JSON subtask plan onto branches, with 100% deterministic fallback."""
    parsed = _try_parse_json_object(plan_text)
    raw_tasks: list[dict[str, Any]] = []
    plan_summary = ""
    if isinstance(parsed, dict):
        plan_summary = str(parsed.get("plan_summary") or parsed.get("summary") or "").strip()[:300]
        for key in ("subtasks", "branches", "tasks"):
            val = parsed.get(key)
            if isinstance(val, list):
                raw_tasks = [item for item in val if isinstance(item, dict)]
                break

    used_structured = False
    defaults = _DEFAULT_ROLES_ONE if len(branches) == 1 else _DEFAULT_ROLES_TWO

    # Map tasks by worker_index / branch_id if provided, else positional.
    assigned: dict[int, dict[str, Any]] = {}
    for pos, task in enumerate(raw_tasks):
        target_idx: int | None = None
        if isinstance(task.get("worker_index"), int) and 0 <= task["worker_index"] < len(branches):
            target_idx = task["worker_index"]
        elif isinstance(task.get("collab_branch_id"), str):
            bid = task["collab_branch_id"].strip()
            for b_idx, br in enumerate(branches):
                if br["collab_branch_id"] == bid:
                    target_idx = b_idx
                    break
        if target_idx is None and pos < len(branches):
            target_idx = pos
        if target_idx is not None and target_idx not in assigned:
            assigned[target_idx] = task

    for idx, branch in enumerate(branches):
        default_role, default_title, default_prompt = defaults[min(idx, len(defaults) - 1)]
        task = assigned.get(idx)
        if task:
            title = str(task.get("title") or task.get("task_title") or "").strip()[:160]
            instructions = str(
                task.get("instructions")
                or task.get("prompt")
                or task.get("objective")
                or task.get("description")
                or ""
            ).strip()[:2000]
            role = str(task.get("role") or "").strip()[:120]
            if title and instructions:
                used_structured = True
                if role:
                    branch["role"] = role
                    branch["agent_label"] = f"{role} · {branch['harness_name']}"
                branch["task_title"] = title
                branch["task_prompt"] = instructions
                continue

        # Deterministic fallback for this branch
        fallback_role = branch.get("role") or default_role
        branch["role"] = fallback_role
        branch["agent_label"] = f"{fallback_role} · {branch['harness_name']}"
        branch["task_title"] = f"{default_title}（{user_prompt.splitlines()[0][:36]}）"
        branch["task_prompt"] = f"针对研究主题「{user_prompt[:500]}」，{default_prompt}"

    if not plan_summary:
        branch_titles = " / ".join(f"{b['harness_name']}({b['role']})" for b in branches)
        plan_summary = (
            f"已将任务拆解为 {len(branches)} 个并行协作者分支：{branch_titles}"
            if used_structured
            else f"主底座未返回结构化 JSON，已启用确定性分工方案分配 {len(branches)} 个并行分支：{branch_titles}"
        )
    return plan_summary, used_structured


def build_lead_plan_instructions(
    *,
    workspace_dir: Path,
    as_of: str | None = None,
    deep_research: bool = False,
) -> str:
    as_of_clause = f"\n- 历史研究时点（PIT as_of）：{as_of}。" if as_of else ""
    deep_clause = (
        "\n- **深度研究两级专题分发**：本轮已叠加「深度研究」协议，请将整体研究课题拆分为清晰的**一级主专题（`1.` `2.` `3.` …）**并分配给不同协作者分支并行推进，在每个子任务 `instructions` 中明确该分支需要深入拆解的**二级具体小问（如 `1.1`、`1.2`）**及对应 `artifacts/notes/` 过程笔记产出。"
        if deep_research
        else ""
    )
    return (
        "你是 Research Workbench FinGPT 多底座协同模式下的**主底座规划协调者（Lead Planner）**。\n"
        "- 当前处于 **阶段 1/3（任务拆解 Plan）**：你的唯一任务是将用户研究问题拆解为互不重叠、可并行执行的子任务，分配给下方列出的协作者底座。\n"
        "- 本阶段不要撰写最终报告，也不要修改工作区文件，只需直接输出一段严格合法的 JSON（用 ```json ... ``` 包裹）：\n"
        "```json\n"
        "{\n"
        '  "plan_summary": "一句话概括分工思路",\n'
        '  "subtasks": [\n'
        "    {\n"
        '      "worker_index": 0,\n'
        '      "role": "子任务角色标签",\n'
        '      "title": "简洁子任务标题",\n'
        '      "instructions": "明确该协作者需要查询的数据、验算口径、产出文件与交付要点"\n'
        "    }\n"
        "  ]\n"
        "}\n"
        "```\n"
        f"- 会话工作目录：`{workspace_dir}`（本阶段只读规划）。"
        f"{deep_clause}"
        f"{as_of_clause}"
    )


def build_lead_plan_prompt(
    *,
    user_prompt: str,
    branches: list[dict[str, Any]],
    workspace_files: list[dict[str, Any]],
) -> str:
    worker_lines = [
        (
            f"- worker_index={idx} | branch_id=`{b['collab_branch_id']}` | "
            f"底座={b['harness_name']} ({b['model_id'] or 'default'}) | "
            f"建议角色={b['role']} | 专属产物目录=`{b['artifact_dir']}/`"
        )
        for idx, b in enumerate(branches)
    ]
    sections = [
        "【多底座协同 · 阶段 1：主底座任务拆解】",
        f"## 用户研究问题\n{user_prompt}",
        "## 本轮参与并行执行的协作者清单\n" + "\n".join(worker_lines),
    ]
    if workspace_files:
        flist = "\n".join(f"- `{f['path']}`" for f in workspace_files[:25])
        sections.append("## 会话工作区现有文件\n" + flist)
    sections.append(
        "请直接输出包含 `plan_summary` 与 `subtasks`（长度与协作者数量一致）的 ```json``` 计划块。"
    )
    return "\n\n".join(sections)


def build_worker_instructions(
    *,
    workspace_dir: Path,
    branch: dict[str, Any],
    as_of: str | None = None,
    explicit_skills_block: str = "",
    deep_research: bool = False,
) -> str:
    as_of_clause = (
        f"\n- 历史研究时点约束（PIT as_of）：{as_of}。严禁使用晚于 {as_of} 的未来信息。"
        if as_of
        else ""
    )
    deep_clause = (
        "\n- **深度研究子专题协议**：请将你负责的一级主专题拆解为 2–4 个二级具体小问（如 `1.1`、`1.2`），逐小问调用 DataHub/知识库/Python/交互活图表（`.chart.json`）取证验算，并将过程笔记与数据产物写入你的专属产物目录供主底座汇总。"
        if deep_research
        else ""
    )
    skills_clause = f"\n\n{explicit_skills_block.strip()}" if explicit_skills_block.strip() else ""
    return (
        "你是 Research Workbench FinGPT 多底座协同模式下的**并行研究协作者（Worker）**。\n"
        f"- 你的分支标识：`{branch['collab_branch_id']}`（角色：{branch['role']}）\n"
        "- 工具优先级：金融行情、财务、估值、PIT 实证、私有知识库、研报库与情报日历优先调用工作台 `rwb-datahub` MCP 工具（/mcp/harness），联网搜索作为补充，严禁编造数据。\n"
        f"- **产物写入隔离铁律**：你可以只读访问当前会话工作区 `{workspace_dir}` 内的既有 `uploads/`、`references/` 与既有产物；"
        f"**但你新创建的任何 Python 脚本、CSV 数据表、研究笔记或图表必须全部写入你的专属目录 `{branch['artifact_dir']}/`**，"
        "严禁覆盖其他分支或根目录的既有产物。\n"
        "- 「一边执行、一边说明」：在关键取数/验算步骤间用 1-2 句简洁中文说明当前进展。\n"
        "- 交付形式：请直接输出本分支的结构化深度研究子报告（含核心发现、量化表格、风险点与行内 `[S1]` 编号引用），供主底座汇总。"
        "不要在文末重复罗列裸 URL 列表或文件路径表。"
        f"{deep_clause}"
        f"{as_of_clause}"
        f"{skills_clause}"
    )


def build_worker_prompt(
    *,
    user_prompt: str,
    branch: dict[str, Any],
    base_context_prompt: str,
) -> str:
    return (
        f"【多底座协同 · 阶段 2：并行协作者分支 `{branch['collab_branch_id']}`】\n"
        f"- 你的角色：{branch['role']}\n"
        f"- 子任务标题：{branch['task_title']}\n"
        f"- 专属产物写入目录：`{branch['artifact_dir']}/`\n\n"
        f"## 本分支具体分工指令\n{branch['task_prompt']}\n\n"
        f"## 原始研究问题与会话上下文\n{base_context_prompt or user_prompt}\n\n"
        "请严格聚焦上述分工完成取数、验算与分析，输出高密度、可直接被主底座采纳汇总的分支研究结论。"
    )


def build_lead_synthesis_instructions(
    *,
    workspace_dir: Path,
    as_of: str | None = None,
    explicit_skills_block: str = "",
    deep_research: bool = False,
) -> str:
    as_of_clause = (
        f"\n- 历史研究时点约束（PIT as_of）：{as_of}。严禁使用晚于 {as_of} 的未来信息。"
        if as_of
        else ""
    )
    deep_clause = (
        "\n- **深度研究两级清单收口**：本轮处于「深度研究」协议，请在汇总阶段同步维护 `artifacts/todo.md` 两级树状进度清单（一级主专题 `1.` × 二级小问 `1.1`），确保已完成子项均勾选 `[x]`，并综合全部专题过程笔记与数据图表输出机构级完整研报。"
        if deep_research
        else ""
    )
    skills_clause = f"\n\n{explicit_skills_block.strip()}" if explicit_skills_block.strip() else ""
    return (
        "你是 Research Workbench FinGPT 多底座协同模式下的**主底座总控汇总者（Lead Synthesizer）**。\n"
        "- 当前处于 **阶段 3/3（终稿汇总 Synthesis）**：请综合全部并行协作者的独立研究成果、工作区底稿与权威来源账本，撰写出完整、一致、机构级的最终深度研报。\n"
        "- 若多分支结论存在分歧或口径差异，必须显式对比并说明采信逻辑；必要时可补充少量定向核验查询。\n"
        "- **单分支失败透明披露铁律**：若有任何协作者分支执行失败，你必须在最终报告中**显式披露失败的协作者名称、失败原因与由此带来的覆盖缺口**，严禁静默掩盖或假装该分支已完成。\n"
        "- 正文使用行内简洁引用（如 `[S1]`）与内嵌图表（`![标题](artifacts/...)`）；**禁止在报告末尾重复罗列「外部网页来源」裸 URL 清单或「交付文件」路径表**。\n"
        f"{build_citation_discipline_rule()}\n"
        f"- 严守工作区隔离边界：仅限访问当前会话工作目录 `{workspace_dir}`。"
        f"{deep_clause}"
        f"{as_of_clause}"
        f"{skills_clause}"
    )


def build_lead_synthesis_prompt(
    *,
    user_prompt: str,
    plan_summary: str,
    branches: list[dict[str, Any]],
    branch_outputs: dict[str, str],
    sources: list[dict[str, Any]],
    workspace_files: list[dict[str, Any]],
    as_of: str | None = None,
) -> str:
    sections: list[str] = [
        "【多底座协同 · 阶段 3：主底座终稿汇总】",
        f"## 原始研究问题\n{user_prompt}",
        f"## 阶段 1 分工摘要\n{plan_summary}",
    ]
    if as_of:
        sections.append(f"## 历史研究时点（PIT as_of）\n{as_of}")

    succeeded_blocks: list[str] = []
    failed_lines: list[str] = []
    for br in branches:
        bid = br["collab_branch_id"]
        if br["status"] == "completed":
            out_text = str(branch_outputs.get(bid) or br.get("summary_excerpt") or "").strip()[
                :20000
            ]
            art_note = (
                "\n- 产出文件：" + "、".join(f"`{p}`" for p in br.get("artifact_paths") or [])
                if br.get("artifact_paths")
                else ""
            )
            succeeded_blocks.append(
                f"### 协作者分支 `{bid}` · {br['agent_label']} ({br['model_id'] or 'default'})\n"
                f"- 分工：{br['task_title']}\n"
                f"- 耗时：{br.get('elapsed_ms')} ms{art_note}\n\n"
                f"{out_text or '（该分支已完成但未返回正文文本）'}"
            )
        else:
            failed_lines.append(
                f"- `{bid}` · {br['agent_label']}（角色：{br['role']}，状态：{br['status']}）："
                f"{br.get('error') or '执行中断或未返回有效结果'}"
            )

    if succeeded_blocks:
        sections.append("## 成功协作者分支成果\n\n" + "\n\n".join(succeeded_blocks))
    else:
        sections.append(
            "## 成功协作者分支成果\n（无协作者分支成功返回；请主底座直接基于可用数据源完成核心回答，并如实披露全部分支失败情况。）"
        )

    if failed_lines:
        sections.append(
            "## 失败 / 未完成协作者分支（必须在最终报告中显式透明披露，严禁静默吞错）\n"
            + "\n".join(failed_lines)
        )

    source_ledger_block = build_authoritative_source_ledger_block(
        sources,
        workspace_files=workspace_files,
    )
    if source_ledger_block:
        sections.append(source_ledger_block)

    if workspace_files:
        flist = "\n".join(
            f"- `{f['path']}` ({f.get('size_bytes', 0)} bytes)" for f in workspace_files[:40]
        )
        sections.append("## 当前会话工作区全部文件\n" + flist)

    sections.append(
        "## 汇总要求\n"
        "请整合上述各分支成果与权威来源，输出结构完整、结论鲜明、数据口径统一的最终机构级投研报告。"
    )
    return "\n\n".join(sections)


def ensure_failed_branch_disclosure(
    final_text: str,
    failed_branches: list[dict[str, Any]],
) -> str:
    """Guarantee failed branches are transparently disclosed in the final report (never silently swallowed)."""
    if not failed_branches:
        return final_text
    text = str(final_text or "")
    missing: list[dict[str, Any]] = []
    for br in failed_branches:
        bid = str(br.get("collab_branch_id") or "")
        hname = str(br.get("harness_name") or "")
        role = str(br.get("role") or "")
        # Require explicit mention of failure alongside branch/harness/role
        has_mention = (bid and bid in text) or (hname and hname in text) or (role and role in text)
        has_fail_word = any(
            tok in text for tok in ("失败", "降级", "中断", "未能完成", "未返回", "异常", "failed")
        )
        if not (has_mention and has_fail_word):
            missing.append(br)
    if not missing:
        return text

    lines = [
        "",
        "---",
        "> **多底座协同分支失败披露（系统自动核验补充）**",
    ]
    for br in missing:
        err = str(br.get("error") or "执行失败").strip()[:240]
        lines.append(
            f"> - **{br.get('agent_label') or br.get('harness_name')}**（`{br.get('collab_branch_id')}`）："
            f"执行失败并已降级跳过 — {err}"
        )
    return (text.rstrip() + "\n" + "\n".join(lines)).strip()


def _make_adapter_for_spec(
    orch: FinGPTHarnessOrchestrator,
    spec: dict[str, Any],
) -> tuple[HarnessAdapter, HarnessAdapter | None, str]:
    effective_transport = str(spec.get("effective_transport") or "cli").lower()
    preferred_transport = str(spec.get("preferred_transport") or "auto").lower()
    if effective_transport == "acp":
        fallback = orch._adapter_factory(spec) if preferred_transport == "auto" else None
        return AcpAdapter(pool=orch.acp_pool), fallback, "acp"
    transport = "http" if effective_transport == "http" else "cli"
    return orch._adapter_factory(spec), None, transport


def _build_adapter_ctx(
    orch: FinGPTHarnessOrchestrator,
    *,
    sid: str,
    turn_id: str,
    spec: dict[str, Any],
    mode: str,
    prompt: str,
    system_instructions: str,
    workspace_dir: Path,
    mcp_config: Any,
) -> AdapterContext:
    policy = mode_permission_policy(mode)
    return AdapterContext(
        session_id=sid,
        turn_id=turn_id,
        harness_id=spec["id"],
        harness_name=spec.get("name") or spec["id"],
        adapter_type=spec["adapter_type"],
        model=spec["effective_model"],
        reasoning_effort=spec["effective_reasoning_effort"],
        mode=mode,
        prompt=prompt,
        system_instructions=system_instructions,
        workspace_dir=workspace_dir,
        policy=policy,
        mcp_config=mcp_config,
        resume_session_id=None,
        command=str(spec.get("command") or ""),
        executable_path=str(spec.get("executable_path") or ""),
        args=list(spec.get("args") or []),
        input_mode=str(spec.get("input_mode") or "stdin"),
        model_flag=(
            str(spec["model_flag"])
            if "model_flag" in spec and spec["model_flag"] is not None
            else "--model"
        ),
        endpoint_url=str(spec.get("endpoint_url") or ""),
        transport=str(spec.get("transport") or "cli"),
        preferred_transport=str(spec.get("preferred_transport") or "auto").lower(),
        effective_transport=str(spec.get("effective_transport") or "cli").lower(),
        acp_command=str(spec.get("acp_command") or ""),
        acp_args=list(spec.get("acp_args") or []),
        resolved_acp_command=str(spec.get("resolved_acp_command") or ""),
        headers=dict(spec.get("headers") or {}),
        auth_token=spec.get("auth_token"),
        timeout_seconds=float(spec.get("timeout_seconds") or 600.0),
        stop_grace_seconds=orch.stop_grace_seconds,
    )


async def run_collaboration_turn(
    orch: FinGPTHarnessOrchestrator,
    *,
    sid: str,
    turn_id: str,
    user_prompt: str,
    base_context_prompt: str,
    lead_spec: dict[str, Any],
    resolved_workers: list[dict[str, Any]],
    turn_meta: dict[str, Any],
    collaboration_meta: dict[str, Any],
    effective_as_of: str | None = None,
    explicit_skills_block: str = "",
    deep_research: bool = False,
) -> None:
    """Execute the 3-stage explicit multi-harness collaboration pipeline."""
    session_root = orch.store.directory(sid)
    ws = orch._workspace(sid)
    before_snap = ws.snapshot()
    ledger = orch.ledgers.load(sid, session_root)
    started_mono = time.monotonic()

    lead_name = normalize_harness_display_name(lead_spec.get("name") or lead_spec["id"])
    lead_state = collaboration_meta["lead"]
    branches: list[dict[str, Any]] = collaboration_meta["branches"]

    plan_usage = empty_token_usage()
    synth_usage = empty_token_usage()
    plan_elapsed_ms = 0
    synth_elapsed_ms = 0
    final_answer_chunks: list[str] = []
    final_answer_override: str | None = None
    final_status = "completed"
    error_message: str | None = None

    def _is_cancelled() -> bool:
        active_ref = orch._active_turns.get(sid)
        return bool(active_ref is not None and active_ref.cancel_requested)

    def _assistant_msg() -> dict[str, Any] | None:
        for msg in reversed(ledger["messages"]):
            if msg.get("id") == f"assistant-{turn_id}":
                return msg
        return None

    def _sync_turn_meta() -> None:
        turn_meta["turn_kind"] = "collaboration"
        turn_meta["collaboration_meta"] = copy.deepcopy(collaboration_meta)
        turn_meta["token_usage"] = sum_token_usage(
            plan_usage,
            synth_usage,
            *(b.get("usage") for b in branches),
        )
        for entry in reversed(ledger["turns"]):
            if entry.get("turn_id") == turn_id:
                entry.update(turn_meta)
                break

    def _publish_meta() -> None:
        _sync_turn_meta()
        orch._publish(sid, "turn_meta", copy.deepcopy(turn_meta))

    def _scan_workspace_diff(
        *,
        default_attr: dict[str, Any],
        target_branch: dict[str, Any] | None = None,
    ) -> None:
        nonlocal before_snap
        changed = ws.diff_since(before_snap)
        if not changed:
            return
        before_snap = ws.snapshot()
        file_attrs = ledger.setdefault("file_attributions", {})
        branch_by_prefix = {f"{b['artifact_dir'].rstrip('/')}/": b for b in branches}

        for item in changed:
            rel = str(item.get("path") or "")
            matched_branch: dict[str, Any] | None = None
            for prefix, br in branch_by_prefix.items():
                if rel.startswith(prefix):
                    matched_branch = br
                    break
            if matched_branch is None:
                matched_branch = target_branch

            if matched_branch is not None:
                attr = {
                    "collab_branch_id": matched_branch["collab_branch_id"],
                    "agent_label": matched_branch["agent_label"],
                    "harness_id": matched_branch["harness_id"],
                    "model_id": matched_branch["model_id"],
                }
                if rel and rel not in matched_branch["artifact_paths"]:
                    matched_branch["artifact_paths"].append(rel)
            else:
                attr = copy.deepcopy(default_attr)

            if rel:
                file_attrs[rel] = copy.deepcopy(attr)
            enriched = {**item, **attr}
            orch._publish(sid, "workspace_file", enriched)
        ledger["workspace_files"] = ws.list_files()

    async def _run_sub_adapter(
        *,
        adapter: HarnessAdapter,
        fallback_adapter: HarnessAdapter | None,
        ctx: AdapterContext,
        attr: dict[str, Any],
        stream_to_final_answer: bool,
        branch: dict[str, Any] | None = None,
    ) -> tuple[str, dict[str, int | None], str | None]:
        """Run one adapter instance, routing events into the shared ledger & SSE stream."""
        active_ref = orch._active_turns.get(sid)
        if active_ref is not None:
            active_ref.register_adapter(adapter)
            if fallback_adapter is not None:
                active_ref.register_adapter(fallback_adapter)

        local_chunks: list[str] = []
        local_final: str | None = None
        local_usage = empty_token_usage()
        local_error: str | None = None
        emitted_visible = False
        last_persist = time.monotonic()

        async def _consume(cur_adapter: HarnessAdapter) -> None:
            nonlocal local_final, local_usage, local_error, emitted_visible, last_persist
            async for ev in cur_adapter.stream_turn(ctx):
                if _is_cancelled():
                    break
                kind = ev.kind
                data = ev.data

                if kind in {"narration", "narration_delta"}:
                    txt = str(data.get("text") or "").strip()
                    if txt:
                        emitted_visible = True
                        nid = str(data.get("id") or f"tl-narration-{ctx.turn_id}-{uuid4().hex[:6]}")
                        tl = upsert_timeline_item(
                            ledger,
                            item_id=nid,
                            turn_id=turn_id,
                            item_type="narration",
                            kind="narration",
                            status="info",
                            summary=txt,
                            append_summary=(kind == "narration_delta"),
                            **attr,
                        )
                        orch._publish(sid, "narration", copy.deepcopy(tl))
                        orch._publish(sid, "timeline", copy.deepcopy(tl))

                elif kind in {"thinking", "thinking_delta"}:
                    txt = str(data.get("text") or "").strip()
                    if txt:
                        emitted_visible = True
                        sid_step = str(data.get("id") or f"thinking-{ctx.turn_id}")
                        step = upsert_step(
                            ledger,
                            step_id=sid_step,
                            turn_id=turn_id,
                            kind="thinking",
                            title=str(data.get("title") or "思考过程"),
                            status=(
                                "running"
                                if kind == "thinking_delta"
                                else str(data.get("status") or "completed")
                            ),
                            summary=txt,
                            **attr,
                        )
                        orch._publish(sid, "thinking", copy.deepcopy(step))
                        tl = upsert_timeline_item(
                            ledger,
                            item_id=f"tl-{sid_step}",
                            turn_id=turn_id,
                            item_type="action",
                            kind="thinking",
                            status="running" if kind == "thinking_delta" else "completed",
                            summary=txt[:300],
                            detail=txt,
                            append_summary=(kind == "thinking_delta"),
                            **attr,
                        )
                        orch._publish(sid, "timeline", copy.deepcopy(tl))

                elif kind == "tool_call":
                    emitted_visible = True
                    raw_tool = str(data.get("tool_name") or "tool")
                    inner_tool, inner_args = unwrap_tool_call(raw_tool, data.get("arguments"))
                    skill_id, skill_name = extract_skill_identity(inner_tool, inner_args)
                    if skill_id and not skill_name:
                        skill_name = orch._lookup_skill_name(skill_id)
                    cid = str(data.get("call_id") or f"call-{ctx.turn_id}-{uuid4().hex[:6]}")
                    summary_label = format_tool_summary(
                        inner_tool,
                        inner_args,
                        skill_name=skill_name,
                        skill_id=skill_id,
                    )
                    step = upsert_step(
                        ledger,
                        step_id=cid,
                        turn_id=turn_id,
                        kind="tool_call",
                        title=summary_label,
                        tool_name=inner_tool,
                        status="running",
                        arguments=inner_args,
                        **attr,
                    )
                    tl = upsert_timeline_item(
                        ledger,
                        item_id=f"tl-{cid}",
                        turn_id=turn_id,
                        item_type="action",
                        kind=classify_tool_timeline_kind(inner_tool),
                        status="running",
                        summary=summary_label,
                        tool_name=inner_tool,
                        inner_tool_name=inner_tool,
                        skill_id=skill_id,
                        skill_name=skill_name,
                        **attr,
                    )
                    orch._publish(sid, "tool_call", copy.deepcopy(step))
                    orch._publish(sid, "timeline", copy.deepcopy(tl))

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
                            src.update(attr)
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
                    cid = str(data.get("call_id") or f"call-{ctx.turn_id}-{inner_tool}")
                    summary_label = format_tool_summary(
                        inner_tool,
                        inner_args,
                        skill_name=skill_name,
                        skill_id=skill_id,
                    )
                    step = upsert_step(
                        ledger,
                        step_id=cid,
                        turn_id=turn_id,
                        kind="tool_call",
                        title=summary_label,
                        tool_name=inner_tool,
                        status="failed" if is_failed else raw_status,
                        arguments=inner_args,
                        result_summary=clean_detail,
                        source_ids=[s["id"] for s in extracted],
                        duration_ms=data.get("duration_ms"),
                        **attr,
                    )
                    tl = upsert_timeline_item(
                        ledger,
                        item_id=f"tl-{cid}",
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
                        **attr,
                    )
                    orch._publish(sid, "tool_call", copy.deepcopy(step))
                    orch._publish(sid, "timeline", copy.deepcopy(tl))
                    if not is_datahub_tool(inner_tool):
                        _scan_workspace_diff(default_attr=attr, target_branch=branch)
                    orch.ledgers.save(sid, session_root, ledger)

                elif kind == "source":
                    emitted_visible = True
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
                        **attr,
                    )
                    orch._publish(sid, "source", copy.deepcopy(src))
                    orch.ledgers.save(sid, session_root, ledger)

                elif kind == "workspace_file_hint":
                    _scan_workspace_diff(default_attr=attr, target_branch=branch)
                    orch.ledgers.save(sid, session_root, ledger)

                elif kind == "answer_delta":
                    chunk = str(data.get("text") or "")
                    if chunk:
                        emitted_visible = True
                        local_chunks.append(chunk)
                        if stream_to_final_answer:
                            final_answer_chunks.append(chunk)
                            msg = _assistant_msg()
                            if msg is not None:
                                msg["text"] = "".join(final_answer_chunks)
                            orch._publish(sid, "delta", {"turn_id": turn_id, "text": chunk})

                elif kind == "answer_final":
                    text = str(data.get("text") or "")
                    if text:
                        emitted_visible = True
                        local_final = text
                        if stream_to_final_answer:
                            nonlocal final_answer_override
                            final_answer_override = text
                            msg = _assistant_msg()
                            if msg is not None:
                                msg["text"] = text
                            if not final_answer_chunks:
                                orch._publish(sid, "delta", {"turn_id": turn_id, "text": text})

                elif kind == "usage":
                    local_usage = merge_token_usage(local_usage, data.get("token_usage"))
                    if branch is not None:
                        branch["usage"] = copy.deepcopy(local_usage)
                        _publish_meta()

                elif kind == "error":
                    if _is_cancelled():
                        continue
                    local_error = str(data.get("message") or "外置底座执行异常")[:1000]

                now_mono = time.monotonic()
                if now_mono - last_persist >= 0.35:
                    orch.ledgers.save(sid, session_root, ledger)
                    last_persist = now_mono

        try:
            await _consume(adapter)
        except AcpHandshakeError as exc:
            if (
                fallback_adapter is not None
                and ctx.preferred_transport == "auto"
                and not emitted_visible
            ):
                log.warning(
                    "fingpt_collab_acp_fallback_to_cli",
                    session_id=sid,
                    turn_id=turn_id,
                    harness_id=ctx.harness_id,
                    reason=str(exc)[:300],
                )
                await _consume(fallback_adapter)
            else:
                raise

        text_out = local_final if local_final is not None else "".join(local_chunks)
        return text_out, local_usage, local_error

    try:
        # ------------------------------------------------------------------
        # Stage 1: Lead Plan (Task Decomposition with Deterministic Fallback)
        # ------------------------------------------------------------------
        plan_started = time.monotonic()
        lead_plan_attr = {
            "agent_label": f"主底座规划 · {lead_name}",
            "harness_id": lead_spec["id"],
            "model_id": lead_spec["effective_model"],
        }
        plan_mcp = orch.mcp_bridge.prepare_turn_config(
            session_root=session_root,
            session_id=sid,
            turn_id=f"{turn_id}-plan",
            harness_id=lead_spec["id"],
            as_of=effective_as_of,
        )
        plan_text = ""
        plan_err: str | None = None
        try:
            plan_adapter, plan_fallback, _ = _make_adapter_for_spec(orch, lead_spec)
            plan_ctx = _build_adapter_ctx(
                orch,
                sid=sid,
                turn_id=f"{turn_id}-plan",
                spec=lead_spec,
                mode="quick",
                prompt=build_lead_plan_prompt(
                    user_prompt=user_prompt,
                    branches=branches,
                    workspace_files=ws.list_files(),
                ),
                system_instructions=build_lead_plan_instructions(
                    workspace_dir=ws.root,
                    as_of=effective_as_of,
                    deep_research=deep_research,
                ),
                workspace_dir=ws.root,
                mcp_config=plan_mcp,
            )
            try:
                plan_text, plan_usage, plan_err = await _run_sub_adapter(
                    adapter=plan_adapter,
                    fallback_adapter=plan_fallback,
                    ctx=plan_ctx,
                    attr=lead_plan_attr,
                    stream_to_final_answer=False,
                    branch=None,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                plan_err = str(exc)[:600] or type(exc).__name__
                log.warning(
                    "fingpt_collab_lead_plan_fallback",
                    session_id=sid,
                    turn_id=turn_id,
                    error_type=type(exc).__name__,
                )
        finally:
            plan_mcp.cleanup()

        plan_elapsed_ms = max(0, int((time.monotonic() - plan_started) * 1000))
        lead_state["elapsed_ms"] = plan_elapsed_ms
        lead_state["usage"] = copy.deepcopy(plan_usage)

        if _is_cancelled():
            final_status = "cancelled"
            lead_state["status"] = "cancelled"
            for br in branches:
                br["status"] = "cancelled"
            collaboration_meta["stage"] = "cancelled"
            return

        plan_summary, used_structured = apply_lead_plan_to_branches(
            plan_text,
            branches,
            user_prompt,
        )
        if plan_err and not used_structured:
            plan_summary = f"主底座规划异常（{plan_err[:120]}），已启用确定性默认分工"

        # Update ledger plan checklist with Stage 1 + Branches + Stage 3
        plan_items_raw = [
            {"id": "collab-plan", "title": f"主底座任务拆解（{lead_name}）", "status": "completed"},
            *[
                {
                    "id": b["collab_branch_id"],
                    "title": f"{b['agent_label']}：{b['task_title']}",
                    "status": "pending",
                }
                for b in branches
            ],
            {
                "id": "collab-synthesis",
                "title": f"主底座终稿汇总（{lead_name}）",
                "status": "pending",
            },
        ]
        norm_plan = normalize_plan_items(plan_items_raw, turn_id=turn_id)
        ledger["plan"] = [
            p for p in ledger.get("plan", []) if p.get("turn_id") != turn_id
        ] + norm_plan

        plan_tl = upsert_timeline_item(
            ledger,
            item_id=f"tl-collab-plan-{turn_id}",
            turn_id=turn_id,
            item_type="system_milestone",
            kind="collab_plan",
            status="completed",
            summary=plan_summary,
            detail="\n".join(f"- {b['agent_label']}：{b['task_title']}" for b in branches),
            duration_ms=plan_elapsed_ms,
            **lead_plan_attr,
        )
        _sync_turn_meta()
        orch.ledgers.save(sid, session_root, ledger)
        orch._publish(
            sid,
            "collab_plan",
            {
                "turn_id": turn_id,
                "stage": "plan",
                "lead": copy.deepcopy(lead_state),
                "branches": copy.deepcopy(branches),
                "plan_summary": plan_summary,
                "structured_plan": used_structured,
            },
        )
        orch._publish(sid, "plan", {"turn_id": turn_id, "items": norm_plan})
        orch._publish(sid, "timeline", copy.deepcopy(plan_tl))
        orch._publish(sid, "turn_meta", copy.deepcopy(turn_meta))
        orch._publish_snapshot(sid)

        # ------------------------------------------------------------------
        # Stage 2: Parallel Worker Execution
        # ------------------------------------------------------------------
        collaboration_meta["stage"] = "workers"
        lead_state["status"] = "pending"
        branch_outputs: dict[str, str] = {}

        async def _execute_worker_branch(idx: int) -> None:
            branch = branches[idx]
            worker_spec = resolved_workers[idx]["spec"]
            branch_id = branch["collab_branch_id"]
            branch_attr = {
                "collab_branch_id": branch_id,
                "agent_label": branch["agent_label"],
                "harness_id": worker_spec["id"],
                "model_id": worker_spec["effective_model"],
            }
            if _is_cancelled():
                branch["status"] = "cancelled"
                return

            ws.ensure_artifact_subdir(branch["artifact_dir"])
            branch_started = time.monotonic()
            branch["status"] = "running"
            for p_item in ledger.get("plan", []):
                if p_item.get("turn_id") == turn_id and p_item.get("id") == branch_id:
                    p_item["status"] = "in_progress"

            br_tl = upsert_timeline_item(
                ledger,
                item_id=f"tl-branch-{turn_id}-{branch_id}",
                turn_id=turn_id,
                item_type="system_milestone",
                kind="collab_branch",
                status="running",
                summary=f"{branch['agent_label']} 开始执行：{branch['task_title']}",
                **branch_attr,
            )
            _sync_turn_meta()
            orch.ledgers.save(sid, session_root, ledger)
            orch._publish(
                sid,
                "collab_branch_status",
                {
                    "turn_id": turn_id,
                    "stage": "workers",
                    "branch": copy.deepcopy(branch),
                },
            )
            orch._publish(sid, "timeline", copy.deepcopy(br_tl))
            orch._publish(sid, "turn_meta", copy.deepcopy(turn_meta))

            worker_mcp = orch.mcp_bridge.prepare_turn_config(
                session_root=session_root,
                session_id=sid,
                turn_id=f"{turn_id}-{branch_id}",
                harness_id=worker_spec["id"],
                as_of=effective_as_of,
            )
            try:
                worker_adapter, worker_fallback, _ = _make_adapter_for_spec(orch, worker_spec)
                worker_ctx = _build_adapter_ctx(
                    orch,
                    sid=sid,
                    turn_id=f"{turn_id}-{branch_id}",
                    spec=worker_spec,
                    mode="agent",
                    prompt=build_worker_prompt(
                        user_prompt=user_prompt,
                        branch=branch,
                        base_context_prompt=base_context_prompt,
                    ),
                    system_instructions=build_worker_instructions(
                        workspace_dir=ws.root,
                        branch=branch,
                        as_of=effective_as_of,
                        explicit_skills_block=explicit_skills_block,
                        deep_research=deep_research,
                    ),
                    workspace_dir=ws.root,
                    mcp_config=worker_mcp,
                )
                out_text, w_usage, w_err = await _run_sub_adapter(
                    adapter=worker_adapter,
                    fallback_adapter=worker_fallback,
                    ctx=worker_ctx,
                    attr=branch_attr,
                    stream_to_final_answer=False,
                    branch=branch,
                )
                branch["elapsed_ms"] = max(0, int((time.monotonic() - branch_started) * 1000))
                branch["usage"] = copy.deepcopy(w_usage)
                _scan_workspace_diff(default_attr=branch_attr, target_branch=branch)

                if _is_cancelled():
                    branch["status"] = "cancelled"
                    branch["error"] = None
                elif w_err:
                    branch["status"] = "failed"
                    branch["error"] = w_err
                    branch_outputs[branch_id] = out_text
                    branch["summary_excerpt"] = out_text.strip()[:400]
                    upsert_step(
                        ledger,
                        step_id=f"branch-err-{turn_id}-{branch_id}",
                        turn_id=turn_id,
                        kind="step",
                        title=f"{branch['agent_label']} 执行失败",
                        status="failed",
                        summary=w_err,
                        duration_ms=branch["elapsed_ms"],
                        **branch_attr,
                    )
                else:
                    branch["status"] = "completed"
                    branch["error"] = None
                    branch_outputs[branch_id] = out_text
                    branch["summary_excerpt"] = out_text.strip()[:400]
            except asyncio.CancelledError:
                branch["elapsed_ms"] = max(0, int((time.monotonic() - branch_started) * 1000))
                branch["status"] = "cancelled"
                _scan_workspace_diff(default_attr=branch_attr, target_branch=branch)
                raise
            except Exception as exc:  # noqa: BLE001
                err_msg = str(exc)[:1000] or type(exc).__name__
                branch["elapsed_ms"] = max(0, int((time.monotonic() - branch_started) * 1000))
                branch["status"] = "failed"
                branch["error"] = err_msg
                _scan_workspace_diff(default_attr=branch_attr, target_branch=branch)
                log.warning(
                    "fingpt_collab_worker_branch_failed",
                    session_id=sid,
                    turn_id=turn_id,
                    branch_id=branch_id,
                    harness_id=worker_spec["id"],
                    error_type=type(exc).__name__,
                )
                upsert_step(
                    ledger,
                    step_id=f"branch-err-{turn_id}-{branch_id}",
                    turn_id=turn_id,
                    kind="step",
                    title=f"{branch['agent_label']} 执行失败",
                    status="failed",
                    summary=err_msg,
                    duration_ms=branch["elapsed_ms"],
                    **branch_attr,
                )
            finally:
                worker_mcp.cleanup()
                # Ensure branch plan status & timeline milestone reflect final branch state.
                plan_st = "completed" if branch["status"] == "completed" else "failed"
                for p_item in ledger.get("plan", []):
                    if p_item.get("turn_id") == turn_id and p_item.get("id") == branch_id:
                        p_item["status"] = plan_st

                tl_status = "completed" if branch["status"] == "completed" else "failed"
                tl_summary = (
                    f"{branch['agent_label']} 已完成：{branch['task_title']}"
                    if branch["status"] == "completed"
                    else (
                        f"{branch['agent_label']} 已停止"
                        if branch["status"] == "cancelled"
                        else f"{branch['agent_label']} 失败降级：{branch.get('error') or '执行异常'}"
                    )
                )
                done_tl = upsert_timeline_item(
                    ledger,
                    item_id=f"tl-branch-{turn_id}-{branch_id}",
                    turn_id=turn_id,
                    item_type="system_milestone",
                    kind="collab_branch",
                    status=tl_status,
                    summary=tl_summary,
                    detail=branch.get("error") or branch.get("summary_excerpt") or None,
                    duration_ms=branch.get("elapsed_ms"),
                    **branch_attr,
                )
                _sync_turn_meta()
                orch.ledgers.save(sid, session_root, ledger)
                orch._publish(
                    sid,
                    "collab_branch_status",
                    {
                        "turn_id": turn_id,
                        "stage": "workers",
                        "branch": copy.deepcopy(branch),
                    },
                )
                orch._publish(sid, "timeline", copy.deepcopy(done_tl))
                orch._publish(sid, "turn_meta", copy.deepcopy(turn_meta))

        worker_tasks = [
            asyncio.create_task(
                _execute_worker_branch(idx),
                name=f"fingpt-collab-{sid[:8]}-{branches[idx]['collab_branch_id']}",
            )
            for idx in range(len(branches))
        ]
        active_ref = orch._active_turns.get(sid)
        if active_ref is not None:
            for wt in worker_tasks:
                active_ref.register_task(wt)

        await asyncio.gather(*worker_tasks, return_exceptions=True)

        if _is_cancelled():
            final_status = "cancelled"
            lead_state["status"] = "cancelled"
            for br in branches:
                if br["status"] in {"pending", "running"}:
                    br["status"] = "cancelled"
            collaboration_meta["stage"] = "cancelled"
            return

        # ------------------------------------------------------------------
        # Stage 3: Lead Synthesis (Incorporate Workers + Disclose Failures)
        # ------------------------------------------------------------------
        failed_branches = [copy.deepcopy(b) for b in branches if b.get("status") == "failed"]
        collaboration_meta["stage"] = "synthesis"
        lead_state["status"] = "running"
        for p_item in ledger.get("plan", []):
            if p_item.get("turn_id") == turn_id and p_item.get("id") == "collab-synthesis":
                p_item["status"] = "in_progress"

        lead_synth_attr = {
            "agent_label": f"主底座汇总 · {lead_name}",
            "harness_id": lead_spec["id"],
            "model_id": lead_spec["effective_model"],
        }
        synth_tl_start = upsert_timeline_item(
            ledger,
            item_id=f"tl-collab-synth-{turn_id}",
            turn_id=turn_id,
            item_type="system_milestone",
            kind="collab_synthesis",
            status="running",
            summary=(
                f"{lead_name} 正在汇总协作者成果（含 {len(failed_branches)} 个失败分支透明披露）"
                if failed_branches
                else f"{lead_name} 正在汇总全部 {len(branches)} 个协作者分支成果"
            ),
            **lead_synth_attr,
        )
        _sync_turn_meta()
        orch.ledgers.save(sid, session_root, ledger)
        orch._publish(
            sid,
            "collab_synthesis",
            {
                "turn_id": turn_id,
                "stage": "synthesis",
                "status": "running",
                "failed_branches": copy.deepcopy(failed_branches),
                "lead_elapsed_ms": lead_state.get("elapsed_ms"),
                "lead_usage": copy.deepcopy(lead_state.get("usage")),
            },
        )
        orch._publish(sid, "timeline", copy.deepcopy(synth_tl_start))
        orch._publish(sid, "turn_meta", copy.deepcopy(turn_meta))

        synth_started = time.monotonic()
        synth_mcp = orch.mcp_bridge.prepare_turn_config(
            session_root=session_root,
            session_id=sid,
            turn_id=f"{turn_id}-synth",
            harness_id=lead_spec["id"],
            as_of=effective_as_of,
        )
        synth_err: str | None = None
        try:
            synth_adapter, synth_fallback, _ = _make_adapter_for_spec(orch, lead_spec)
            synth_ctx = _build_adapter_ctx(
                orch,
                sid=sid,
                turn_id=f"{turn_id}-synth",
                spec=lead_spec,
                mode="agent",
                prompt=build_lead_synthesis_prompt(
                    user_prompt=user_prompt,
                    plan_summary=plan_summary,
                    branches=branches,
                    branch_outputs=branch_outputs,
                    sources=ledger.get("sources", []),
                    workspace_files=ws.list_files(),
                    as_of=effective_as_of,
                ),
                system_instructions=build_lead_synthesis_instructions(
                    workspace_dir=ws.root,
                    as_of=effective_as_of,
                    explicit_skills_block=explicit_skills_block,
                    deep_research=deep_research,
                ),
                workspace_dir=ws.root,
                mcp_config=synth_mcp,
            )
            _, synth_usage, synth_err = await _run_sub_adapter(
                adapter=synth_adapter,
                fallback_adapter=synth_fallback,
                ctx=synth_ctx,
                attr=lead_synth_attr,
                stream_to_final_answer=True,
                branch=None,
            )
        finally:
            synth_mcp.cleanup()

        synth_elapsed_ms = max(0, int((time.monotonic() - synth_started) * 1000))
        lead_total_elapsed = plan_elapsed_ms + synth_elapsed_ms
        lead_total_usage = sum_token_usage(plan_usage, synth_usage)
        lead_state["elapsed_ms"] = lead_total_elapsed
        lead_state["usage"] = copy.deepcopy(lead_total_usage)

        if _is_cancelled():
            final_status = "cancelled"
            lead_state["status"] = "cancelled"
            collaboration_meta["stage"] = "cancelled"
        elif synth_err:
            final_status = "failed"
            error_message = synth_err
            lead_state["status"] = "failed"
            collaboration_meta["stage"] = "failed"
            upsert_step(
                ledger,
                step_id=f"error-{turn_id}",
                turn_id=turn_id,
                kind="step",
                title="主底座汇总异常",
                status="failed",
                summary=synth_err,
                **lead_synth_attr,
            )
            orch._publish(sid, "error", {"turn_id": turn_id, "message": synth_err})
        else:
            final_status = "completed"
            lead_state["status"] = "completed"
            collaboration_meta["stage"] = "completed"

        synth_done_tl = upsert_timeline_item(
            ledger,
            item_id=f"tl-collab-synth-{turn_id}",
            turn_id=turn_id,
            item_type="system_milestone",
            kind="collab_synthesis",
            status="completed" if final_status == "completed" else "failed",
            summary=(
                f"{lead_name} 已完成多底座终稿汇总"
                if final_status == "completed"
                else (
                    f"{lead_name} 汇总已停止"
                    if final_status == "cancelled"
                    else f"{lead_name} 汇总失败：{error_message or '执行异常'}"
                )
            ),
            duration_ms=synth_elapsed_ms,
            **lead_synth_attr,
        )
        orch._publish(
            sid,
            "collab_synthesis",
            {
                "turn_id": turn_id,
                "stage": "synthesis",
                "status": final_status,
                "failed_branches": copy.deepcopy(failed_branches),
                "lead_elapsed_ms": lead_total_elapsed,
                "lead_usage": copy.deepcopy(lead_total_usage),
            },
        )
        orch._publish(sid, "timeline", copy.deepcopy(synth_done_tl))

    except asyncio.CancelledError:
        final_status = "cancelled"
        lead_state["status"] = "cancelled"
        for br in branches:
            if br["status"] in {"pending", "running"}:
                br["status"] = "cancelled"
        collaboration_meta["stage"] = "cancelled"
        log.info("fingpt_collab_turn_cancelled", session_id=sid, turn_id=turn_id)
    except Exception as exc:  # noqa: BLE001 - collaboration orchestration boundary
        final_status = "failed"
        error_message = str(exc)[:1000] or type(exc).__name__
        lead_state["status"] = "failed"
        collaboration_meta["stage"] = "failed"
        log.warning(
            "fingpt_collab_turn_failed",
            session_id=sid,
            turn_id=turn_id,
            error_type=type(exc).__name__,
        )
        upsert_step(
            ledger,
            step_id=f"error-{turn_id}",
            turn_id=turn_id,
            kind="step",
            title="多底座协同执行失败",
            status="failed",
            summary=error_message,
        )
        orch._publish(sid, "error", {"turn_id": turn_id, "message": error_message})
    finally:
        _scan_workspace_diff(
            default_attr={
                "agent_label": f"主底座汇总 · {lead_name}",
                "harness_id": lead_spec["id"],
                "model_id": lead_spec["effective_model"],
            }
        )
        ledger["workspace_files"] = ws.list_files()

        for step in ledger["steps"]:
            if step.get("turn_id") == turn_id and step.get("status") == "running":
                step["status"] = "cancelled" if final_status == "cancelled" else "failed"
        for p_item in ledger["plan"]:
            if p_item.get("turn_id") == turn_id and p_item.get("status") in {
                "in_progress",
                "pending",
            }:
                if p_item.get("id") == "collab-synthesis" and final_status == "completed":
                    p_item["status"] = "completed"
                elif final_status in {"cancelled", "failed"}:
                    p_item["status"] = "failed"

        duration_ms = max(0, int((time.monotonic() - started_mono) * 1000))
        turn_meta["status"] = final_status
        turn_meta["duration_ms"] = duration_ms
        _sync_turn_meta()

        final_text = (
            final_answer_override
            if final_answer_override is not None
            else "".join(final_answer_chunks)
        )
        failed_branches_final = [b for b in branches if b.get("status") == "failed"]
        if final_status == "completed" and failed_branches_final:
            disclosed_text = ensure_failed_branch_disclosure(final_text, failed_branches_final)
            if disclosed_text != final_text:
                appended_tail = disclosed_text[len(final_text) :]
                if appended_tail:
                    orch._publish(sid, "delta", {"turn_id": turn_id, "text": appended_tail})
                final_text = disclosed_text

        if final_text and ledger.get("sources"):
            reconciled = reconcile_report_citations(
                final_text,
                ledger["sources"],
                ledger=ledger,
                turn_id=turn_id,
                workspace_files=ledger.get("workspace_files"),
            )
            final_text = reconciled.text

        msg = _assistant_msg()
        if msg is not None:
            msg["text"] = final_text
            msg["streaming"] = False
            msg["turn_kind"] = "collaboration"
            msg["collaboration_meta"] = copy.deepcopy(collaboration_meta)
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
                agent_label=f"主底座汇总 · {lead_name}",
                harness_id=lead_spec["id"],
                model_id=lead_spec["effective_model"],
            )
            orch._publish(sid, "timeline", copy.deepcopy(final_tl))

        if final_status == "completed":
            ledger["last_executed_harness_id"] = lead_spec["id"]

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
            "turn_kind": "collaboration",
            "status": final_status,
            "error": error_message,
            "turn_meta": copy.deepcopy(turn_meta),
            "collaboration_meta": copy.deepcopy(collaboration_meta),
        }
        orch._publish(sid, "turn_end", copy.deepcopy(end_payload))
        orch._publish_snapshot(sid)
        if bool(ledger.get("notify_on_complete", False)) and final_status in {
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
                    summary=(final_text or error_message or "").strip()[:500],
                    status=final_status,
                    channel_ids=notify_channels,
                    harness_name=lead_name,
                    model=str(lead_spec.get("effective_model") or ""),
                )
        if final_status == "cancelled":
            orch._publish(sid, "cancelled", copy.deepcopy(end_payload))
        orch._publish(sid, "done", copy.deepcopy(end_payload))
