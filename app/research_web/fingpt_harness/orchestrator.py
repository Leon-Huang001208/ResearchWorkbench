"""FinGPT M1 External Harness Orchestrator: lifecycle, switching, handoff, and live SSE."""

from __future__ import annotations

import asyncio
import copy
import json
import os
import time
from collections import deque
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

from core.observability import get_logger

from ..store import Store
from ..tenant_policy import local_data_bridge_required
from .adapters import (
    AcpAdapter,
    AcpHandshakeError,
    AcpProcessPool,
    AdapterContext,
    HarnessAdapter,
    get_adapter,
    resolve_binary,
)
from .branch_rerun import resolve_branch_rerun_target, run_branch_rerun
from .citations import (
    build_authoritative_source_ledger_block,
    build_citation_discipline_rule,
    reconcile_report_citations,
)
from .collaboration import (
    build_initial_collaboration_meta,
    run_collaboration_turn,
    validate_collaboration_config,
)
from .cross_review import (
    build_cross_review_instructions,
    build_cross_review_meta,
    build_cross_review_prompt,
    normalize_cross_review_perspective,
    resolve_cross_review_target,
    run_cross_review_turn,
)
from .events import (
    BUILTIN_ENGINE_IDS,
    SESSION_FAMILY_EXTERNAL,
    VALID_MODES,
    HarnessRuntimeError,
    SessionLedgerStore,
    append_source,
    apply_file_attributions,
    build_turn_meta,
    classify_tool_timeline_kind,
    deduplicate_sources,
    empty_token_usage,
    extract_skill_identity,
    format_source_query_group,
    format_tool_summary,
    is_meta_discovery_tool,
    merge_token_usage,
    normalize_focus_selections,
    normalize_harness_display_name,
    normalize_inline_tokens,
    normalize_plan_items,
    normalize_reasoning_effort,
    normalize_referenced_materials,
    normalize_referenced_tickers,
    project_session_detail,
    project_session_summary,
    resolve_mode_and_deep_research,
    sum_token_usage,
    unwrap_mcp_error_message,
    unwrap_tool_call,
    upsert_step,
    upsert_timeline_item,
    validate_as_of_date,
)
from .file_preview import structured_file_preview
from .linkages import has_configured_delivery_channels
from .mcp_bridge import (
    HarnessMCPBridge,
    extract_sources_from_tool_result,
    is_datahub_tool,
)
from .notes import (
    SessionNotesStore,
    export_user_notes,
    parse_workspace_todo,
    project_ai_note_groups,
    project_ai_notes,
)
from .subagents import (
    MAX_CONCURRENT_SUBAGENTS,
    TurnSubagentSession,
    format_chapter_spec_directives,
    normalize_confirmed_outline,
    partition_outline_chapters,
    run_confirmed_outline_turn,
)
from .workspace import MAX_UPLOAD_FILES, SessionWorkspace, mode_permission_policy

log = get_logger(__name__)

_DEFAULT_FALLBACK_HARNESSES: dict[str, dict[str, Any]] = {
    "builtin-codex": {
        "id": "builtin-codex",
        "name": "Codex CLI",
        "kind": "local_cli",
        "adapter_type": "codex",
        "builtin": True,
        "fingpt_supported": True,
        "command": "codex",
        "args": ["exec", "--json", "-"],
        "input_mode": "stdin",
        "default_model": "",
        "models": [],
        "model_flag": "-m",
        "timeout_seconds": 600,
    },
    "builtin-claude": {
        "id": "builtin-claude",
        "name": "Claude Code",
        "kind": "local_cli",
        "adapter_type": "claude_code",
        "builtin": True,
        "fingpt_supported": True,
        "command": "claude",
        "args": ["-p", "--output-format", "stream-json", "--verbose"],
        "input_mode": "stdin",
        "default_model": "",
        "models": [],
        "model_flag": "--model",
        "timeout_seconds": 600,
    },
    "builtin-agy": {
        "id": "builtin-agy",
        "name": "Antigravity",
        "kind": "local_cli",
        "adapter_type": "antigravity",
        "builtin": True,
        "fingpt_supported": True,
        "command": "agy",
        "args": ["-p", "--output-format", "stream-json"],
        "supports_acp": True,
        "acp_command": "agy",
        "acp_args": ["acp"],
        "preferred_transport": "auto",
        "input_mode": "stdin",
        "default_model": "",
        "models": [],
        "model_flag": "--model",
        "timeout_seconds": 600,
    },
    "builtin-external-dsh": {
        "id": "builtin-external-dsh",
        "name": "DeepSeek Harness",
        "kind": "external_dsh",
        "adapter_type": "external_dsh",
        "builtin": True,
        "fingpt_supported": True,
        "command": "dsh",
        "args": ["--profile", "headless", "--json", "-"],
        "endpoint_url": "",
        "transport": "cli",
        "input_mode": "stdin",
        "default_model": "",
        "models": [],
        "model_flag": "",
        "timeout_seconds": 600,
    },
    "builtin-opencode": {
        "id": "builtin-opencode",
        "name": "OpenCode",
        "kind": "local_cli",
        "adapter_type": "generic_cli",
        "builtin": True,
        "fingpt_supported": True,
        "command": "opencode",
        "args": ["run", "{prompt}"],
        "supports_acp": True,
        "acp_command": "opencode",
        "acp_args": ["acp"],
        "preferred_transport": "auto",
        "input_mode": "arg",
        "default_model": "",
        "models": [],
        "model_flag": "-m",
        "timeout_seconds": 600,
    },
    "builtin-openclaw": {
        "id": "builtin-openclaw",
        "name": "OpenClaw",
        "kind": "local_cli",
        "adapter_type": "generic_cli",
        "builtin": True,
        "fingpt_supported": True,
        "command": "openclaw",
        "args": ["agent", "--local", "-m", "{prompt}"],
        "input_mode": "arg",
        "default_model": "",
        "models": [],
        "model_flag": "",
        "timeout_seconds": 600,
    },
    "builtin-hermes": {
        "id": "builtin-hermes",
        "name": "Hermes Agent",
        "kind": "local_cli",
        "adapter_type": "generic_cli",
        "builtin": True,
        "fingpt_supported": True,
        "command": "hermes-agent",
        "args": ["-q", "{prompt}"],
        "supports_acp": True,
        "acp_command": "hermes-acp",
        "acp_args": [],
        "preferred_transport": "auto",
        "input_mode": "arg",
        "default_model": "",
        "models": [],
        "model_flag": "--model",
        "timeout_seconds": 600,
    },
}

_EXCLUDED_HARNESS_TOKENS = ("workbuddy", "t3-code", "t3_code", "t3code", "claude-desktop")


def is_external_harness_allowed(*, service_only: bool = False) -> bool:
    """Fail-closed access check: only primary/trusted single-user/admin accounts may use external harnesses."""
    if service_only:
        return False
    if os.environ.get("RWB_EXTERNAL_HARNESS_DISABLED") == "1":
        return False
    if os.environ.get("RWB_EXTERNAL_HARNESS_ENABLED") == "0":
        return False
    return not local_data_bridge_required()


def require_external_harness_access(*, service_only: bool = False) -> None:
    if not is_external_harness_allowed(service_only=service_only):
        log.warning("fingpt_external_harness_access_denied")
        raise HarnessRuntimeError(
            "仅主管理员/本机受信账户可使用外置 Harness",
            "external_harness_forbidden",
            403,
        )


def is_builtin_engine_id(harness_id: str | None) -> bool:
    return str(harness_id or "").strip().lower() in BUILTIN_ENGINE_IDS


def build_mode_instructions(
    mode: str,
    *,
    workspace_dir: Path,
    as_of: str | None = None,
    explicit_skills_block: str = "",
    deep_research: bool | None = None,
    plan_first: bool = False,
    existing_sources: list[dict[str, Any]] | None = None,
) -> str:
    """Build adaptive V3-M2 FinGPT instructions (free Agent by default vs 2-level AlphaEngine Deep Research & /plan)."""
    policy = mode_permission_policy(mode)
    is_deep = bool(deep_research) if deep_research is not None else policy.mode in {"deep", "agent"}

    if plan_first:
        deep_plan_hint = (
            "\n- 本次已开启「深度研究」：用户确认提纲后将按一级专题**分章并行派发子智能体**（最多 5 路）独立取证并统一综合；因此请将提纲合理拆分为 **3–5 个彼此独立、边界清晰的一级专题**（附二级小问 `1.1` / `1.2`），便于确认后直接并行开跑。"
            if is_deep
            else ""
        )
        mode_rules = (
            "当前指令：先出研究提纲确认模式（`/plan`）。\n"
            "- 本轮仅执行轻量只读核查（可调用少量只读 DataHub、知识库或工作区文件确认核心口径与数据可得性；若涉及多标的或多维快速摸底，可调用 `spawn_research_subagent(..., read_only=true)` 并行派发 1–3 个轻量只读子智能体再用 `wait_research_subagents` 汇总），**严禁立即撰写完整研报、批量编写脚本或生成大量产物文件**。\n"
            "- 请直接输出结构化研究提纲：拟拆解的一级主专题与二级具体小问（`1.` / `1.1`）、拟调用的数据源与口径假设、关键待确认问题，并在结尾明确询问用户确认或补充后再正式启动执行。"
            f"{deep_plan_hint}"
        )
    elif is_deep:
        mode_rules = (
            "当前模式：深度研究模式（`deep_research=true`，AlphaEngine 两级树状加强 + 单层子智能体并行协议）。\n"
            "- **第一步（两级拆解与统一工作台子智能体并行派发）**：将研究课题拆解为 **一级主专题（3–6 项：`1.` `2.` `3.` …）× 二级具体小问（`1.1` `1.2` …）** 写入 `artifacts/todo.md`；对互不依赖的独立专题，**一律统一调用工作台 MCP 提供的 `spawn_research_subagent`（最多并发 5 路，单层 depth=1）+ `wait_research_subagents`** 为每个专题分配独立干净上下文并落盘至 `artifacts/subagents/`，**严禁调用各 CLI 自带私有子代理或 collaboration 工具（如 `collaboration*`、`Agent`、`Task`）**，确保所有外部 Harness 行为一致并在前端呈现统一的子智能体实时进度轨。\n"
            "- **第二步（取证、验算与过程笔记沉淀）**：围绕各小问调用工作台 DataHub 精确数据、私有知识库/研报库、Python 量化验算（`.py`/`.csv`/多工作表配色 `.xlsx`）与交互式活图表（`artifacts/*.chart.json` v2，支持 line/bar/dual_axis/area/scatter、多视图 `views`/`default_view`、水平阈值参考线 `reference_lines`、图例指标 `series[].badge`、拐点 `data_labels`、`footnote` 及最多 2,500 点高频净值曲线，以 `![标题](artifacts/xxx.chart.json)` 内嵌）；每完成一个二级小问或将专题过程笔记写入 `artifacts/notes/` 后，**立即同步把 `artifacts/todo.md` 对应条目由 `- [ ]` 勾选为 `- [x]`**，切勿等到终稿才统一勾选。\n"
            "- 如未指定投研技能，可按需通过 `list_skills` / `get_skill_guide` / `read_skill_asset` 调用工作台投研方法与大师视角。\n"
            "- **第三步（终稿综合）**：交付前执行自我复核，明确补查数据缺口与矛盾点，基于全部子智能体结论、过程笔记与数据产物综合产出机构级完整深度研报。"
        )
    else:
        mode_rules = (
            "当前模式：常态自由智能 Agent（`deep_research=false`）。\n"
            "- 先给直接、可验证的核心结论，根据问题复杂度直接调用工作台 DataHub MCP 或联网检索快速直出结果（支持快评、核指标、小对比与单点验算）。\n"
            "- **严禁为简单或中等问答强行创建 `artifacts/todo.md` 任务流水线、派发子智能体或编写不必要的重型写盘脚本**，保持回复高效、精准、克制。\n"
            "- 当遇到多标的横向对比、多维度拆解或需并行消化多份长资料/财报时，可按需调用 `spawn_research_subagent`（最多并发 5 路）+ `wait_research_subagents` 隔离上下文并行取证，再由你统一汇总回答。"
        )

    as_of_clause = (
        f"\n- 历史研究时点约束（PIT as_of）：{as_of}。所有行情、财报与事件分析严禁使用晚于 {as_of} 的未来信息。"
        if as_of
        else ""
    )
    skills_clause = f"\n\n{explicit_skills_block.strip()}" if explicit_skills_block.strip() else ""
    existing_sources_block = (
        build_authoritative_source_ledger_block(
            existing_sources,
            max_entries=40,
            max_chars=3600,
        )
        if existing_sources and not plan_first
        else ""
    )
    sources_clause = f"\n\n{existing_sources_block}" if existing_sources_block else ""

    return (
        "你是 Research Workbench FinGPT 专业金融投研终端的外置执行底座，不是代码工程 Agent。\n"
        "- **身份与输出铁律（最高优先级）**：严禁读取宿主用户目录的全局编程规则文件（如 `~/.codex/*`、`~/.claude/*`），"
        "**严禁使用「改了什么 / 结果如何 / 后续注意点」三段式代码交付模板**；最终研究结论与研报正文必须直接完整输出在回复中。\n"
        f"{mode_rules}\n"
        "工具优先级与执行纪律（方案 A：工作台优先、本机叠加）：\n"
        "- 金融行情、财报、估值、宏观、公告、研报、情报日历、PIT 实证、私有知识库与内部报告库，必须优先调用已挂载的工作台 `rwb-datahub` MCP 工具（/mcp/harness），本机工具与联网搜索作为补充；严禁伪造未返回的数据。\n"
        "- 请直接调用具名强类型业务工具（如 `search_assets`、`get_stock_quote`、`get_stock_financials`、`get_stock_valuation`、`get_intel_feed`、`get_economic_calendar`、`search_knowledge`、`search_report_library` 等），避免绕行黑盒包装器 `rwb_datahub_execute_tool`。\n"
        "- 若某工具返回参数校验明细，请按返回的字段约束 1 次修正后重调；若返回静默时段（`quiet_hours`）或口径受限，禁止原地反复重试，请改用兼容口径、其他工具或联网补充。\n"
        "- 「一边执行、一边说明」：在每组工具调用或研究阶段之间，用 1–2 句简洁人话向用户说明当前进展与下一步计划。\n"
        '- 明确允许使用联网搜索补充公开新闻、政策、海外资料与实时资讯；正文只需行内简洁引用（如 `[S1]`）、内嵌交互活图表（`![标题](artifacts/xxx.chart.json)`，严格使用 RWB v2 顶层字段 `{"version":2,"type":"line|bar|dual_axis|area|scatter","title":"...","x_axis":{"categories":[...]},"y_axis":{"unit":"..."},"series":[{"name":"...","data":[...]}],"footnote":"..."}`，严禁 ECharts `option`/`xAxis` 外壳）及可点击产物直链（如 `[底表数据](artifacts/summary.csv)`、`[估值模型](artifacts/model.xlsx)`，点击将直接在右侧研究空间以 Tab 原样预览）。\n'
        f"{build_citation_discipline_rule()}\n"
        "- **禁止在报告末尾重复罗列「外部网页来源（非 DataHub）」裸 URL 清单或「交付文件 / 产物清单」路径表**——右侧「研究空间」已统一托管全部来源链接与工作区文件，保持研报正文收尾干净纯粹。\n"
        f"- 严守工作区隔离边界：所有读写与脚本执行仅限当前会话工作目录 `{workspace_dir}`（`uploads/` 与 `references/` 为**只读用户输入目录**，严禁把 Agent 自行下载的公告/财报/行情 JSON 或临时文件写入 `uploads/` 或 `references/`；所有自行拉取与生成的中间数据、脚本、笔记和交付产物一律写入 `artifacts/`），禁止读取宿主主仓库源码、系统凭据或其他会话目录。"
        f"{as_of_clause}"
        f"{skills_clause}"
        f"{sources_clause}"
    )


def build_referenced_tickers_block(tickers: list[dict[str, Any]]) -> str:
    """Format explicit `@` anchored securities with exact standard codes for direct DataHub calls."""
    if not tickers:
        return ""
    lines = [
        "【本轮用户通过 @ 显式锚定的标准证券标的（请直接使用以下精确证券代码调用 DataHub 工具，无需猜测简称）】"
    ]
    for item in tickers[:20]:
        symbol = str(item.get("symbol") or "").strip()
        if not symbol:
            continue
        name = str(item.get("name") or "").strip()
        market = str(item.get("market") or "").strip()
        asset_type = str(item.get("asset_type") or "").strip()
        parts = [f"标准代码：`{symbol}`"]
        if name:
            parts.insert(0, name)
        if market:
            parts.append(f"市场：{market}")
        if asset_type:
            parts.append(f"类型：{asset_type}")
        lines.append("- " + " | ".join(parts))
    return "\n".join(lines) if len(lines) > 1 else ""


def build_referenced_materials_block(materials: list[dict[str, Any]]) -> str:
    """Format explicit `@` referenced workspace files / frozen knowledge & report materials."""
    if not materials:
        return ""
    lines = [
        "【本轮用户通过 @ 显式引用的研究资料（均已只读挂载至当前会话工作区，请优先精读核验）】"
    ]
    for item in materials[:20]:
        rel = str(item.get("path") or "").strip()
        title = str(item.get("title") or rel)
        stype = str(item.get("source_type") or "session_file")
        extra_bits = [f"来源类型={stype}"]
        if item.get("source_id"):
            extra_bits.append(f"source_id={item['source_id']}")
        if item.get("version"):
            extra_bits.append(f"version={item['version']}")
        lines.append(f"- `{rel}` · {title}（{', '.join(extra_bits)}）")
    return "\n".join(lines) if len(lines) > 1 else ""


def build_focus_selection_block(
    focus_selection: dict[str, Any] | None,
    focus_selections: list[dict[str, Any]] | None = None,
) -> str:
    """Format a targeted partial-revision contract for one or multiple quoted report excerpts."""
    items = normalize_focus_selections(focus_selections, fallback_single=focus_selection)
    if not items:
        return ""
    if len(items) == 1 and not items[0].get("note"):
        norm = items[0]
        lines = [
            "【定向局部追问 / 局部修订契约（Focus Selection）】",
            "用户已在既有报告中划选以下具体段落，请严格聚焦该选段执行核验、补数、展开或重写，**不要从头重复生成整篇完整报告**：",
        ]
        if norm.get("heading"):
            lines.append(f"- 所属章节：{norm['heading']}")
        if norm.get("turn_id"):
            lines.append(f"- 来源轮次：`{norm['turn_id']}`")
        lines.append("- 划选原文：")
        for raw_line in str(norm["text"]).splitlines()[:80]:
            lines.append(f"  > {raw_line}")
        lines.append(
            "- 输出要求：直接给出针对上述选段的核验结论、补充数据/计算或修订后的精炼段落，保持与原报告编号引用口径一致。"
        )
        return "\n".join(lines)

    lines = [
        "【定向引用与批注契约（Quoted Annotations）】",
        f"用户已在既有报告中划选 {len(items)} 处片段并附上批注，请逐条针对性核验、解释、补数或修订，**不要从头重复生成整篇无关章节**：",
    ]
    for idx, norm in enumerate(items, start=1):
        meta_parts: list[str] = []
        if norm.get("heading"):
            meta_parts.append(f"所属章节：{norm['heading']}")
        if norm.get("turn_id"):
            meta_parts.append(f"来源轮次：`{norm['turn_id']}`")
        meta_suffix = f"（{' · '.join(meta_parts)}）" if meta_parts else ""
        lines.append(f"### 引用 {idx}{meta_suffix}")
        lines.append("- 划选原文：")
        for raw_line in str(norm["text"]).splitlines()[:60]:
            lines.append(f"  > {raw_line}")
        if norm.get("note"):
            lines.append(f"- 用户批注：{norm['note']}")
    lines.append(
        "- 输出要求：按引用序号或主题逐条回应用户批注与提问，保持与原报告 `[S#]` 编号引用口径一致。"
    )
    return "\n".join(lines)


def build_checkpoint_resume_prefix(
    ledger: dict[str, Any],
    workspace_files: list[dict[str, Any]],
    *,
    todo_progress: dict[str, Any] | None = None,
    instruction: str | None = None,
    switched_harness_name: str | None = None,
) -> str:
    """Compile a Host checkpoint resume prompt preserving completed steps, sources, files, and unfinished items."""
    steps = [s for s in ledger.get("steps", []) if isinstance(s, dict)]
    completed_steps = [
        s for s in steps if s.get("status") == "completed" and s.get("kind") != "steered"
    ]
    interrupted_steps = [s for s in steps if s.get("status") in {"failed", "cancelled", "running"}]
    sources = deduplicate_sources([s for s in ledger.get("sources", []) if isinstance(s, dict)])

    unchecked_todos: list[str] = []
    if isinstance(todo_progress, dict):
        for item in todo_progress.get("items") or []:
            if isinstance(item, dict) and not item.get("checked") and item.get("text"):
                grp = str(item.get("group") or "").strip()
                prefix = f"[{grp}] " if grp else ""
                unchecked_todos.append(f"{prefix}{item['text']}")

    unfinished_plan: list[str] = []
    for p in ledger.get("plan", []):
        if isinstance(p, dict) and p.get("status") in {"pending", "in_progress", "failed"}:
            title = str(p.get("title") or "").strip()
            if title:
                unfinished_plan.append(f"{title}（{p.get('status')}）")

    lines = [
        "【RWB Host 断点续跑（Checkpoint Resume）指令】",
        (
            f"上一轮研究在中断/失败后已切换由 {switched_harness_name} 从断点无缝接续。"
            if switched_harness_name
            else "上一轮研究因超时、异常或手动停止而中断，现从最后检查点继续推进。"
        ),
        f"- 已落盘进度：已完成步骤 {len(completed_steps)} 项、已采集权威来源 {len(sources)} 份、工作区现有文件 {len(workspace_files)} 个（请直接复用，严禁重复抓取已获取数据）。",
    ]
    if completed_steps:
        highlights = "；".join(
            str(s.get("title") or s.get("tool_name") or "步骤")[:60] for s in completed_steps[-8:]
        )
        lines.append(f"- 最近已完成步骤：{highlights}")
    if interrupted_steps:
        failed_highlights = "；".join(
            str(s.get("title") or s.get("tool_name") or "中断步骤")[:60]
            for s in interrupted_steps[-5:]
        )
        lines.append(f"- 上次中断/待补救点：{failed_highlights}")
    if unchecked_todos:
        lines.append("- 待完成的 `todo.md` 清单项（请优先逐项推进并勾选更新）：")
        for todo_line in unchecked_todos[:15]:
            lines.append(f"  * [ ] {todo_line}")
    elif unfinished_plan:
        lines.append("- 未完成的计划项（请优先推进完成）：")
        for plan_line in unfinished_plan[:10]:
            lines.append(f"  * {plan_line}")
    if workspace_files:
        file_list = "、".join(f"`{f['path']}`" for f in workspace_files[:15])
        lines.append(f"- 当前工作区已有产物与材料：{file_list}")
    if instruction and instruction.strip():
        lines.append(f"- 用户补充续跑要求：{instruction.strip()}")
    return "\n".join(lines)


def build_included_inputs_manifest(included_inputs: list[dict[str, Any]]) -> str:
    """Format included workspace uploads & frozen library references for prompt injection."""
    if not included_inputs:
        return ""
    lines = [
        "【本轮带入的会话输入材料（均位于当前工作区相对路径，可直接精读完整 PDF/Excel/CSV/Markdown）】"
    ]
    for item in included_inputs[:40]:
        path = str(item.get("path") or "")
        title = str(item.get("title") or item.get("name") or path)
        stype = str(item.get("source_type") or "upload")
        size = int(item.get("size_bytes") or 0)
        meta_parts = [f"类型={stype}", f"大小={size} bytes"]
        if item.get("source_id"):
            meta_parts.append(f"source_id={item['source_id']}")
        if item.get("version"):
            meta_parts.append(f"version={item['version']}")
        if item.get("sha256"):
            meta_parts.append(f"sha256={str(item['sha256'])[:12]}")
        lines.append(f"- `{path}` · {title} ({', '.join(meta_parts)})")
    return "\n".join(lines)


def build_handoff_prompt(
    ledger: dict[str, Any],
    workspace_files: list[dict[str, Any]],
    *,
    prompt: str,
    work_notes: str | None = None,
    as_of: str | None = None,
    included_inputs: list[dict[str, Any]] | None = None,
) -> str:
    """Assemble Host authoritative cross-harness handoff context from the session ledger."""
    sections: list[str] = [
        "【RWB Host 跨 Harness 上下文交接包】",
        "以下为当前研究会话已落盘的权威历史上下文，请在此基础上无缝继续研究，不要重复已完成的取数工作：",
    ]

    messages = [m for m in ledger.get("messages", []) if isinstance(m, dict)]
    turns_by_id = {
        t["turn_id"]: t for t in ledger.get("turns", []) if isinstance(t, dict) and t.get("turn_id")
    }
    if messages:
        earlier = messages[:-6]
        recent = messages[-6:]
        if earlier:
            summary_lines: list[str] = []
            for msg in earlier[-10:]:
                role = "用户" if msg.get("role") == "user" else "助手"
                snippet = str(msg.get("text") or "").replace("\n", " ").strip()[:180]
                summary_lines.append(f"- {role}：{snippet}")
            sections.append("## 早期对话摘要\n" + "\n".join(summary_lines))

        recent_lines: list[str] = []
        for msg in recent:
            role = "用户" if msg.get("role") == "user" else "助手"
            tid = msg.get("turn_id")
            meta = turns_by_id.get(tid) if tid else None
            tag = ""
            if msg.get("role") == "assistant" and meta:
                tag = f"（{meta.get('harness_name') or meta.get('harness_id')} · {meta.get('model') or 'default'}）"
            text = str(msg.get("text") or "").strip()[:1500]
            recent_lines.append(f"### {role}{tag}\n{text}")
        sections.append("## 最近对话记录\n" + "\n\n".join(recent_lines))

    source_ledger_block = build_authoritative_source_ledger_block(
        ledger.get("sources") or [],
        workspace_files=workspace_files,
        heading="## 已获取证据与权威来源账本（唯一合法 `[S#]` 引用索引）",
    )
    if source_ledger_block:
        sections.append(source_ledger_block)

    if included_inputs:
        sections.append(build_included_inputs_manifest(included_inputs))
    elif workspace_files:
        file_lines = [
            f"- `{f['path']}` ({f.get('category', 'artifacts')}, {f.get('size_bytes', 0)} bytes)"
            for f in workspace_files[:40]
        ]
        sections.append("## 当前会话工作区已有文件\n" + "\n".join(file_lines))
    if included_inputs and workspace_files:
        artifact_lines = [
            f"- `{f['path']}` ({f.get('category', 'artifacts')}, {f.get('size_bytes', 0)} bytes)"
            for f in workspace_files[:40]
            if f.get("category") == "artifacts"
        ]
        if artifact_lines:
            sections.append("## 当前会话工作区已有产出\n" + "\n".join(artifact_lines))

    if work_notes and work_notes.strip():
        sections.append("## 用户研究笔记（本轮参考上下文）\n" + work_notes.strip()[:4000])

    if as_of:
        sections.append(f"## 历史研究时点（PIT as_of）\n{as_of}")

    sections.append(f"## 本轮最新问题\n{prompt}")
    return "\n\n".join(sections)


MAX_EVENT_BUFFER_SIZE = 2000
EVENT_BUFFER_TTL_SECONDS = 3600.0
MAX_BUFFERED_SESSIONS = 128


@dataclass
class _SessionEventStream:
    last_seq: int = 0
    events: deque[tuple[int, str, dict[str, Any]]] = field(
        default_factory=lambda: deque(maxlen=MAX_EVENT_BUFFER_SIZE)
    )
    updated_at: float = field(default_factory=time.monotonic)


@dataclass
class _ActiveTurn:
    session_id: str
    turn_id: str
    harness_id: str
    adapter: HarnessAdapter | None
    task: asyncio.Task[None]
    cancel_requested: bool = False
    started_monotonic: float = field(default_factory=time.monotonic)
    sub_adapters: list[HarnessAdapter] = field(default_factory=list)
    sub_tasks: list[asyncio.Task[Any]] = field(default_factory=list)

    def register_adapter(self, adapter: HarnessAdapter) -> None:
        if adapter is not None and adapter is not self.adapter and adapter not in self.sub_adapters:
            self.sub_adapters.append(adapter)

    def register_task(self, task: asyncio.Task[Any]) -> None:
        if task is not None and task is not self.task and task not in self.sub_tasks:
            self.sub_tasks.append(task)

    def all_adapters(self) -> list[HarnessAdapter]:
        seen: list[HarnessAdapter] = []
        for ad in (self.adapter, *self.sub_adapters):
            if ad is not None and ad not in seen:
                seen.append(ad)
        return seen


class FinGPTHarnessOrchestrator:
    """Manages external-harness FinGPT sessions, instant switching, handoff, and streaming turns."""

    def __init__(
        self,
        store: Store,
        *,
        harness_registry: Any = None,
        mcp_bridge: HarnessMCPBridge | None = None,
        adapter_factory: Callable[[dict[str, Any]], HarnessAdapter] | None = None,
        history_store: Any = None,
        library_picker: Any = None,
        research_service: Any = None,
        service_only: bool = False,
        stop_grace_seconds: float = 2.0,
    ) -> None:
        self.store = store
        self.harness_registry = harness_registry
        self.mcp_bridge = mcp_bridge or HarnessMCPBridge()
        self._adapter_factory = adapter_factory or get_adapter
        self._history_store = history_store
        self._library_picker = library_picker
        self._research_service = research_service
        self.service_only = service_only
        self.stop_grace_seconds = stop_grace_seconds
        self.ledgers = SessionLedgerStore()
        self.notes = SessionNotesStore()
        self.acp_pool = AcpProcessPool()
        self._active_turns: dict[str, _ActiveTurn] = {}
        self._turn_subagents: dict[str, TurnSubagentSession] = {}
        self._subscribers: dict[str, set[asyncio.Queue[tuple[str, dict[str, Any]]]]] = {}
        self._event_streams: dict[str, _SessionEventStream] = {}

    def _register_turn_subagents(self, turn_id: str, session: TurnSubagentSession) -> None:
        self._turn_subagents[turn_id] = session

    def _unregister_turn_subagents(self, turn_id: str) -> None:
        self._turn_subagents.pop(turn_id, None)

    async def handle_subagent_mcp_call(
        self,
        record: Any,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        """Dispatch `spawn_research_subagent` / `wait_research_subagents` MCP tool calls."""
        sub_session = self._turn_subagents.get(str(getattr(record, "turn_id", "") or ""))
        if sub_session is None:
            raise HarnessRuntimeError(
                "当前轮次未启用子智能体运行时或已结束",
                "subagent_session_unavailable",
                409,
            )
        if tool_name == "spawn_research_subagent":
            return await sub_session.spawn(
                title=str(arguments.get("title") or ""),
                role=str(arguments.get("role") or ""),
                task=str(arguments.get("task") or ""),
                read_only=bool(arguments.get("read_only", False)),
            )
        if tool_name == "wait_research_subagents":
            raw_ids = arguments.get("subagent_ids")
            ids = (
                [str(x).strip() for x in raw_ids if str(x).strip()]
                if isinstance(raw_ids, list)
                else None
            )
            return await sub_session.wait(
                subagent_ids=ids,
                wait_all=bool(arguments.get("wait_all", True)),
                timeout_seconds=float(arguments.get("timeout_seconds") or 45.0),
            )
        raise HarnessRuntimeError(f"未知子智能体工具：{tool_name}", "tool_not_found", 404)

    def get_history_store(self) -> Any:
        if self._history_store is None:
            try:
                from .history_store import FinGPTHistoryStore

                self._history_store = FinGPTHistoryStore(self.store.root, self.store)
            except ImportError as exc:
                raise HarnessRuntimeError(
                    "会话专题文件夹与全文检索模块尚未就绪",
                    "history_store_unavailable",
                    503,
                ) from exc
        return self._history_store

    def get_multi_asset_directory(self) -> Any:
        directory = getattr(self, "_multi_asset_directory", None)
        if directory is None:
            from .multi_asset_directory import MultiAssetDirectory

            directory = MultiAssetDirectory(self.store.root)
            self._multi_asset_directory = directory
        return directory

    def get_library_picker(self, *, research_service: Any = None) -> Any:
        if research_service is not None and self._research_service is None:
            self._research_service = research_service
        if self._library_picker is None:
            try:
                from .library_picker import FinGPTLibraryPicker

                self._library_picker = FinGPTLibraryPicker(self._research_service)
            except ImportError as exc:
                raise HarnessRuntimeError(
                    "知识库与研报库选材模块尚未就绪",
                    "library_picker_unavailable",
                    503,
                ) from exc
        return self._library_picker

    def _check_access(self) -> None:
        require_external_harness_access(service_only=self.service_only)
        if (
            self.harness_registry is not None
            and callable(getattr(self.harness_registry, "is_allowed", None))
            and not self.harness_registry.is_allowed()
        ):
            raise HarnessRuntimeError(
                "仅主管理员/本机受信账户可使用外置 Harness",
                "external_harness_forbidden",
                403,
            )

    def _resolve_harness_spec(
        self,
        harness_id: str,
        *,
        model: str | None = None,
        reasoning_effort: str | None = None,
        require_ready: bool = False,
    ) -> dict[str, Any]:
        cleaned = str(harness_id or "").strip()
        clean_effort = normalize_reasoning_effort(reasoning_effort)
        if not cleaned:
            raise HarnessRuntimeError("请指定外置 Harness", "invalid_harness_id", 422)
        if is_builtin_engine_id(cleaned):
            raise HarnessRuntimeError(
                "外置 Harness 会话不可切换为内置引擎，仅支持在外置 Harness 间切换",
                "harness_family_mismatch",
                409,
            )
        low = cleaned.lower()
        if any(tok in low for tok in _EXCLUDED_HARNESS_TOKENS):
            raise HarnessRuntimeError(
                f"{cleaned} 不支持作为 FinGPT 外置 Harness 运行",
                "harness_not_supported",
                422,
            )

        spec_dict: dict[str, Any] | None = None
        if self.harness_registry is not None:
            resolver = getattr(self.harness_registry, "resolve_for_fingpt", None)
            getter = getattr(self.harness_registry, "get_harness", None)
            if callable(resolver):
                try:
                    try:
                        resolved = resolver(
                            cleaned,
                            model=model,
                            reasoning_effort=clean_effort,
                            require_ready=require_ready,
                        )
                    except TypeError:
                        resolved = resolver(cleaned, model=model, require_ready=require_ready)
                    spec_dict = self._coerce_spec(resolved)
                except Exception as exc:
                    if isinstance(exc, HarnessRuntimeError):
                        raise
                    code = getattr(exc, "code", None)
                    status = getattr(exc, "status", None)
                    if isinstance(code, str) and isinstance(status, int):
                        raise HarnessRuntimeError(str(exc), code, status) from exc
                    raise
            elif callable(getter):
                found = getter(cleaned)
                if found is not None:
                    spec_dict = self._coerce_spec(found)

        if spec_dict is None:
            fallback = _DEFAULT_FALLBACK_HARNESSES.get(cleaned)
            if fallback is not None:
                spec_dict = copy.deepcopy(fallback)
                resolved_bin = resolve_binary(spec_dict.get("command", ""))
                spec_dict["executable_path"] = resolved_bin or ""
                spec_dict["available"] = bool(resolved_bin or spec_dict.get("endpoint_url"))

        if spec_dict is None:
            raise HarnessRuntimeError(
                f"未找到外置 Harness：{cleaned}",
                "harness_not_found",
                404,
            )

        if spec_dict.get("fingpt_supported") is False:
            raise HarnessRuntimeError(
                f"{spec_dict.get('name') or cleaned} 不支持在 FinGPT 中运行",
                "harness_not_supported",
                422,
            )

        if require_ready and spec_dict.get("available") is False:
            has_bin = bool(
                resolve_binary(
                    str(spec_dict.get("command") or ""),
                    fallback_executable=str(spec_dict.get("executable_path") or ""),
                )
            )
            has_endpoint = bool(str(spec_dict.get("endpoint_url") or "").strip())
            if not has_bin and not has_endpoint:
                raise HarnessRuntimeError(
                    f"外置 Harness「{spec_dict.get('name') or cleaned}」尚未就绪，请在设置中检查安装或配置",
                    "harness_not_ready",
                    503,
                )

        spec_model = str(spec_dict.get("model") or "").strip()
        spec_effort = normalize_reasoning_effort(spec_dict.get("reasoning_effort"))
        effective_effort = spec_effort or clean_effort
        if spec_model:
            effective_model = spec_model
        elif isinstance(model, str) and model.strip():
            effective_model = model.strip()
        else:
            effective_model = str(spec_dict.get("default_model") or "").strip()

        # If model_entries defines explicit per-level model_id (e.g. agy variants) and resolver
        # did not already map it, map (base_model, reasoning_effort) -> variant model_id.
        if effective_model and effective_effort:
            for entry in spec_dict.get("model_entries") or []:
                if not isinstance(entry, dict) or entry.get("id") != effective_model:
                    continue
                for level in entry.get("reasoning_levels") or []:
                    if (
                        isinstance(level, dict)
                        and normalize_reasoning_effort(level.get("id")) == effective_effort
                        and isinstance(level.get("model_id"), str)
                        and level["model_id"].strip()
                    ):
                        effective_model = level["model_id"].strip()
                        break

        spec_dict["effective_model"] = effective_model
        spec_dict["effective_reasoning_effort"] = effective_effort

        preferred_transport = str(spec_dict.get("preferred_transport") or "auto").strip().lower()
        acp_command = str(spec_dict.get("acp_command") or "").strip()
        resolved_acp = str(spec_dict.get("resolved_acp_command") or "").strip()
        if not resolved_acp and acp_command:
            resolved_acp = resolve_binary(acp_command) or ""
        supports_acp = bool(spec_dict.get("supports_acp") or acp_command)
        explicit_effective = str(spec_dict.get("effective_transport") or "").strip().lower()
        if explicit_effective in {"acp", "cli", "http", "ws"}:
            effective_transport = explicit_effective
        elif preferred_transport == "acp" or (
            preferred_transport == "auto" and supports_acp and resolved_acp
        ):
            effective_transport = "acp"
        elif str(spec_dict.get("transport") or "").lower() == "http" or (
            spec_dict.get("endpoint_url") and not spec_dict.get("command")
        ):
            effective_transport = "http"
        else:
            effective_transport = "cli"

        spec_dict["supports_acp"] = supports_acp
        spec_dict["acp_command"] = acp_command
        spec_dict["acp_args"] = list(spec_dict.get("acp_args") or [])
        spec_dict["resolved_acp_command"] = resolved_acp
        spec_dict["preferred_transport"] = preferred_transport
        spec_dict["effective_transport"] = effective_transport
        return spec_dict

    @staticmethod
    def _coerce_spec(obj: Any) -> dict[str, Any]:
        if isinstance(obj, dict):
            d = copy.deepcopy(obj)
        elif hasattr(obj, "model_dump") and callable(obj.model_dump):
            d = copy.deepcopy(obj.model_dump())
        else:
            d = {
                k: getattr(obj, k)
                for k in dir(obj)
                if not k.startswith("_") and not callable(getattr(obj, k))
            }
        hid = d.get("id") or d.get("harness_id") or ""
        d["id"] = str(hid)
        d["harness_id"] = str(hid)
        d["adapter_type"] = str(d.get("adapter_type") or d.get("adapter") or "generic_cli")
        d["executable_path"] = str(d.get("executable_path") or d.get("resolved_command") or "")
        d["default_model"] = str(d.get("default_model") or d.get("model") or "")
        d.setdefault("fingpt_supported", True)
        return d

    def _assert_external_session_row(self, sid: str) -> dict[str, Any]:
        row = self.store.session(sid)
        family = row.get("session_family")
        engine = row.get("execution_engine")
        if family != SESSION_FAMILY_EXTERNAL or (
            isinstance(engine, str) and engine.lower() in BUILTIN_ENGINE_IDS
        ):
            raise HarnessRuntimeError(
                "内置会话（AlphaDesk / 内置 DSH）与外置 Harness 会话不可跨体系切换，请新建外置研究会话",
                "harness_family_mismatch",
                409,
            )
        return row

    def _workspace(self, sid: str) -> SessionWorkspace:
        return SessionWorkspace(sid, self.store.directory(sid))

    def _get_event_stream(self, sid: str) -> _SessionEventStream:
        stream = self._event_streams.get(sid)
        if stream is None:
            stream = _SessionEventStream()
            self._event_streams[sid] = stream
        return stream

    def _last_event_seq(self, sid: str) -> int:
        stream = self._event_streams.get(sid)
        return stream.last_seq if stream is not None else 0

    def _prune_event_buffers(self, now_mono: float) -> None:
        if len(self._event_streams) <= 16:
            return
        expired = [
            key
            for key, st in self._event_streams.items()
            if key not in self._active_turns
            and key not in self._subscribers
            and (now_mono - st.updated_at) > EVENT_BUFFER_TTL_SECONDS
        ]
        for key in expired:
            self._event_streams.pop(key, None)
        if len(self._event_streams) > MAX_BUFFERED_SESSIONS:
            idle_keys = sorted(
                (
                    key
                    for key in self._event_streams
                    if key not in self._active_turns and key not in self._subscribers
                ),
                key=lambda k: self._event_streams[k].updated_at,
            )
            excess = len(self._event_streams) - MAX_BUFFERED_SESSIONS
            for key in idle_keys[:excess]:
                self._event_streams.pop(key, None)

    def _publish(self, sid: str, event_name: str, payload: dict[str, Any]) -> int:
        now_mono = time.monotonic()
        stream = self._get_event_stream(sid)
        stream.last_seq += 1
        seq = stream.last_seq
        stream.updated_at = now_mono

        enriched = dict(payload) if isinstance(payload, dict) else {"value": payload}
        enriched["seq"] = seq
        enriched.setdefault("session_id", sid)
        stream.events.append((seq, event_name, enriched))
        self._prune_event_buffers(now_mono)

        queues = self._subscribers.get(sid)
        if not queues:
            return seq
        for queue in list(queues):
            try:
                queue.put_nowait((event_name, enriched))
            except asyncio.QueueFull:
                try:
                    queue.get_nowait()
                    queue.put_nowait((event_name, enriched))
                except (asyncio.QueueEmpty, asyncio.QueueFull):
                    pass
        return seq

    def _publish_snapshot(self, sid: str) -> dict[str, Any]:
        snap = self.detail(sid)
        self._publish(sid, "snapshot", snap)
        return snap

    def has_active_turn(self, sid: str) -> bool:
        return sid in self._active_turns

    def list_sessions(self) -> list[dict[str, Any]]:
        self._check_access()
        items: list[dict[str, Any]] = []
        for sid, row in self.store.data.get("sessions", {}).items():
            if not isinstance(row, dict) or row.get("deleted_at") is not None:
                continue
            if row.get("session_family") != SESSION_FAMILY_EXTERNAL:
                continue
            try:
                ledger = self.ledgers.load(sid, self.store.directory(sid))
            except HarnessRuntimeError:
                ledger = None
            active = self._active_turns.get(sid)
            is_live_running = bool(active and not active.task.done())
            summary = project_session_summary(row, ledger)
            if is_live_running:
                summary["status"] = "running"
            elif summary.get("status") == "running":
                summary["status"] = "interrupted"
            items.append(summary)
        items.sort(key=lambda item: item["updated_at"], reverse=True)
        return items

    def create_session(
        self,
        *,
        harness_id: str,
        model: str | None = None,
        reasoning_effort: str | None = None,
        mode: str | None = None,
        deep_research: bool | None = None,
        title: str | None = None,
        as_of: str | None = None,
        pinned_skills: list[str] | None = None,
    ) -> dict[str, Any]:
        self._check_access()
        validated_as_of = validate_as_of_date(as_of)
        resolved_mode, resolved_deep = resolve_mode_and_deep_research(
            mode,
            deep_research,
            default_mode="quick",
            default_deep=False,
        )
        spec = self._resolve_harness_spec(
            harness_id,
            model=model,
            reasoning_effort=reasoning_effort,
            require_ready=False,
        )
        clean_title = (title or "外置 Harness 研究").strip()[:120] or "外置 Harness 研究"
        clean_pinned = self._normalize_skill_id_list(pinned_skills)
        row = self.store.create("fingpt", clean_title)
        now = time.time()
        row.update(
            session_family=SESSION_FAMILY_EXTERNAL,
            execution_engine=SESSION_FAMILY_EXTERNAL,
            fingpt_terminal=True,
            created=True,
            harness_id=spec["id"],
            harness_name=normalize_harness_display_name(spec.get("name") or spec["id"]),
            model=spec["effective_model"],
            reasoning_effort=spec["effective_reasoning_effort"],
            research_mode=resolved_mode,
            harness_mode=resolved_mode,
            deep_research=resolved_deep,
            as_of=validated_as_of,
            pinned_skills=clean_pinned,
            created_at=now,
            updated_at=now,
        )
        self.store.save()
        sid = row["id"]
        self._workspace(sid)
        ledger = self.ledgers.load(sid, self.store.directory(sid))
        self.ledgers.save(sid, self.store.directory(sid), ledger)
        log.info(
            "fingpt_external_session_created",
            session_id=sid,
            harness_id=spec["id"],
            model=spec["effective_model"],
            reasoning_effort=spec["effective_reasoning_effort"],
            mode=resolved_mode,
            deep_research=resolved_deep,
            pinned_skill_count=len(clean_pinned),
        )
        return self.detail(sid)

    @staticmethod
    def _normalize_skill_id_list(raw: list[str] | None) -> list[str]:
        if not raw:
            return []
        seen: set[str] = set()
        out: list[str] = []
        for item in raw:
            cleaned = str(item or "").strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                out.append(cleaned[:120])
            if len(out) >= 10:
                break
        return out

    def list_available_skills(self, *, query: str = "") -> list[dict[str, Any]]:
        """List enabled public skills from the workbench capability catalog for the `/` Skill picker."""
        self._check_access()
        research = self._research_service
        if research is None:
            return []
        catalog = getattr(research, "capabilities", None)
        if catalog is None:
            return []
        raw_items: list[dict[str, Any]] = []
        try:
            from ..capabilities.discovery import published_skills

            raw_items = list((published_skills(research) or {}).get("items") or [])
        except Exception as exc:  # noqa: BLE001
            log.debug("fingpt_published_skills_fallback", error_type=type(exc).__name__)
            if callable(getattr(catalog, "list", None)):
                try:
                    raw_items = [
                        item
                        for item in (catalog.list("skill") or {}).get("items", [])
                        if isinstance(item, dict) and item.get("enabled") is True
                    ]
                except Exception as exc2:  # noqa: BLE001
                    log.warning("fingpt_skills_list_failed", error_type=type(exc2).__name__)
                    return []

        q_low = str(query or "").strip().lower()
        results: list[dict[str, Any]] = []
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            sid_val = str(item.get("id") or "").strip()
            if not sid_val:
                continue
            name = str(item.get("name") or sid_val).strip()
            desc = str(item.get("description") or item.get("summary") or "").strip()
            category = str(
                item.get("category") or (item.get("facets") or {}).get("category") or "general"
            ).strip()
            inst_group = str(item.get("institute_group") or "").strip()
            inst_group_name = str(item.get("institute_group_name") or "").strip()

            asset_count = 0
            try:
                row = catalog.row(sid_val)
                ver = str(item.get("version") or row.get("version") or "")
                ver_rec = (row.get("versions") or {}).get(ver) or {}
                files = ver_rec.get("files") or []
                asset_count = sum(
                    1
                    for f in files
                    if isinstance(f, dict)
                    and str(f.get("path") or "").strip().lower() not in {"", "skill.md"}
                )
            except Exception:  # noqa: BLE001
                asset_count = int(item.get("asset_count") or 0)

            if q_low:
                haystack = (
                    f"{sid_val} {name} {desc} {category} {inst_group} {inst_group_name}".lower()
                )
                if q_low not in haystack:
                    continue

            results.append(
                {
                    "id": sid_val,
                    "name": name,
                    "description": desc[:240],
                    "category": category,
                    "institute_group": inst_group,
                    "institute_group_name": inst_group_name,
                    "asset_count": asset_count,
                }
            )
        return results

    def _resolve_skill_records(self, skill_ids: list[str]) -> list[dict[str, Any]]:
        """Resolve full Skill instructions & companion files from workbench capabilities."""
        clean_ids = self._normalize_skill_id_list(skill_ids)
        if not clean_ids or self._research_service is None:
            return []
        catalog = getattr(self._research_service, "capabilities", None)
        if catalog is None:
            return []
        resolved: list[dict[str, Any]] = []
        decode_fn = None
        try:
            from ..capabilities.storage import decode_file as _decode_file

            decode_fn = _decode_file
        except ImportError:
            decode_fn = None

        for skill_id in clean_ids:
            try:
                row = catalog.row(skill_id)
            except Exception as exc:  # noqa: BLE001
                log.debug(
                    "fingpt_skill_lookup_skipped",
                    skill_id=skill_id,
                    error_type=type(exc).__name__,
                )
                continue
            if not isinstance(row, dict) or row.get("kind") != "skill" or not row.get("enabled"):
                continue
            ver_key = str(row.get("version") or "")
            ver_rec = (row.get("versions") or {}).get(ver_key)
            if not isinstance(ver_rec, dict):
                continue
            instructions = str(ver_rec.get("instructions") or "").strip()
            name = str(row.get("name") or skill_id).strip()
            companion_files: list[dict[str, Any]] = []
            for entry in ver_rec.get("files") or []:
                if not isinstance(entry, dict):
                    continue
                path_str = str(entry.get("path") or "").strip()
                if not path_str or path_str.lower() == "skill.md":
                    continue
                raw_bytes: bytes | None = None
                if isinstance(entry.get("content"), str):
                    raw_bytes = entry["content"].encode("utf-8")
                elif decode_fn is not None:
                    try:
                        raw_bytes = decode_fn(entry)
                    except Exception:  # noqa: BLE001
                        raw_bytes = None
                if raw_bytes is not None:
                    companion_files.append({"path": path_str, "bytes": raw_bytes})
            resolved.append(
                {
                    "id": skill_id,
                    "name": name,
                    "instructions": instructions,
                    "files": companion_files,
                }
            )
        return resolved

    def _lookup_skill_name(self, skill_id: str | None) -> str | None:
        if not skill_id:
            return None
        research = self._research_service
        catalog = getattr(research, "capabilities", None) if research is not None else None
        if catalog is None:
            return None
        try:
            row = catalog.row(skill_id)
            if isinstance(row, dict) and row.get("name"):
                return str(row["name"]).strip()
        except Exception:  # noqa: BLE001
            return None
        return None

    def _build_mounted_capabilities(
        self,
        row: dict[str, Any],
        ledger: dict[str, Any],
    ) -> dict[str, Any]:
        kb_enabled = False
        research = self._research_service
        if research is not None:
            kb = getattr(research, "knowledge", None)
            if kb is not None and callable(getattr(kb, "status", None)):
                try:
                    kb_st = kb.status() or {}
                    kb_enabled = bool(kb_st.get("enabled") and kb_st.get("configured", True))
                except Exception:  # noqa: BLE001
                    kb_enabled = False

        pinned_ids = self._normalize_skill_id_list(row.get("pinned_skills"))
        pinned_set = set(pinned_ids)
        pinned_objs = [
            {"id": sid_val, "name": self._lookup_skill_name(sid_val) or sid_val}
            for sid_val in pinned_ids
        ]

        active_by_id: dict[str, dict[str, Any]] = {}
        for p in pinned_objs:
            active_by_id[p["id"]] = {
                "id": p["id"],
                "name": p["name"],
                "pinned": True,
                "source": "explicit",
            }
        turns = [t for t in ledger.get("turns", []) if isinstance(t, dict)]
        if turns:
            for item in turns[-1].get("active_skills") or []:
                if not isinstance(item, dict) or not item.get("id"):
                    continue
                sk_id = str(item["id"])
                if sk_id not in active_by_id:
                    active_by_id[sk_id] = {
                        "id": sk_id,
                        "name": str(item.get("name") or self._lookup_skill_name(sk_id) or sk_id),
                        "pinned": sk_id in pinned_set,
                        "source": str(item.get("source") or "explicit"),
                    }
        auto_map = ledger.get("auto_skills")
        if isinstance(auto_map, dict):
            for sk_id, sk_name in auto_map.items():
                if sk_id not in active_by_id:
                    active_by_id[sk_id] = {
                        "id": str(sk_id),
                        "name": str(sk_name or self._lookup_skill_name(sk_id) or sk_id),
                        "pinned": str(sk_id) in pinned_set,
                        "source": "auto",
                    }

        return {
            "mcp_modules": [
                {"id": "datahub", "label": "DataHub", "enabled": True},
                {"id": "pit", "label": "PIT", "enabled": True},
                {"id": "knowledge", "label": "知识库", "enabled": kb_enabled},
                {"id": "reports", "label": "研报库", "enabled": True},
                {"id": "intel", "label": "情报日历", "enabled": True},
                {"id": "skills", "label": "Skills", "enabled": True},
            ],
            "active_skills": list(active_by_id.values()),
            "pinned_skills": pinned_objs,
            "as_of": row.get("as_of"),
        }

    def update_context(
        self,
        sid: str,
        *,
        pinned_skills: list[str] | None = None,
        as_of: str | None = None,
        clear_as_of: bool = False,
        notify_on_complete: bool | None = None,
        notify_channel_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Update session-level pinned skills, historical as_of research date, and explicit completion notifications."""
        self._check_access()
        row = self._assert_external_session_row(sid)
        validated_as_of = (
            validate_as_of_date(as_of) if (not clear_as_of and as_of is not None) else None
        )
        if pinned_skills is not None:
            row["pinned_skills"] = self._normalize_skill_id_list(pinned_skills)
        if clear_as_of:
            row["as_of"] = None
        elif as_of is not None:
            row["as_of"] = validated_as_of

        if notify_on_complete is not None or notify_channel_ids is not None:
            session_root = self.store.directory(sid)
            ledger = self.ledgers.load(sid, session_root)
            if notify_on_complete is not None:
                ledger["notify_on_complete"] = bool(notify_on_complete)
            if notify_channel_ids is not None:
                clean_channels: list[str] = []
                seen_ch: set[str] = set()
                for raw_ch in notify_channel_ids:
                    ch = str(raw_ch or "").strip()
                    if ch and ch not in seen_ch:
                        seen_ch.add(ch)
                        clean_channels.append(ch[:120])
                        if len(clean_channels) >= 10:
                            break
                ledger["notify_channel_ids"] = clean_channels
            self.ledgers.save(sid, session_root, ledger)

        row["updated_at"] = time.time()
        self.store.save()
        log.info(
            "fingpt_external_context_updated",
            session_id=sid,
            pinned_skill_count=len(row.get("pinned_skills") or []),
            has_as_of=bool(row.get("as_of")),
            notify_on_complete=notify_on_complete,
        )
        return self._publish_snapshot(sid)

    def switch_harness(
        self,
        sid: str,
        *,
        harness_id: str,
        model: str | None = None,
        reasoning_effort: str | None = None,
        mode: str | None = None,
        deep_research: bool | None = None,
    ) -> dict[str, Any]:
        """Instant millisecond session harness/model switch; never scans history or blocks on other sessions."""
        self._check_access()
        row = self._assert_external_session_row(sid)
        resolved_mode: str | None = None
        resolved_deep: bool | None = None
        if mode is not None or deep_research is not None:
            resolved_mode, resolved_deep = resolve_mode_and_deep_research(
                mode,
                deep_research,
                default_mode=str(row.get("research_mode") or "quick"),
                default_deep=(
                    row.get("deep_research") if isinstance(row.get("deep_research"), bool) else None
                ),
            )
        spec = self._resolve_harness_spec(
            harness_id,
            model=model,
            reasoning_effort=reasoning_effort,
            require_ready=False,
        )

        row["harness_id"] = spec["id"]
        row["harness_name"] = normalize_harness_display_name(spec.get("name") or spec["id"])
        row["model"] = spec["effective_model"]
        row["reasoning_effort"] = spec["effective_reasoning_effort"]
        if resolved_mode is not None:
            row["research_mode"] = resolved_mode
            row["harness_mode"] = resolved_mode
            row["deep_research"] = bool(resolved_deep)
        row["updated_at"] = time.time()
        self.store.save()

        # Lightweight preference sync (never invokes legacy configure_model).
        if self.harness_registry is not None and callable(
            getattr(self.harness_registry, "set_preference", None)
        ):
            try:
                try:
                    self.harness_registry.set_preference(
                        spec["id"],
                        model=spec["effective_model"] or None,
                        reasoning_effort=spec["effective_reasoning_effort"],
                    )
                except TypeError:
                    self.harness_registry.set_preference(
                        spec["id"],
                        model=spec["effective_model"] or None,
                    )
            except Exception as exc:  # noqa: BLE001 - preference sync must not block session switch
                log.warning(
                    "fingpt_harness_preference_sync_failed",
                    session_id=sid,
                    error_type=type(exc).__name__,
                )

        log.info(
            "fingpt_external_harness_switched",
            session_id=sid,
            harness_id=spec["id"],
            model=spec["effective_model"],
            reasoning_effort=spec["effective_reasoning_effort"],
            mode=row.get("research_mode"),
        )
        return self._publish_snapshot(sid)

    def _session_organization(self, sid: str, row: dict[str, Any]) -> dict[str, Any]:
        if self._history_store is not None and callable(
            getattr(self._history_store, "get_organization", None)
        ):
            try:
                return dict(self._history_store.get_organization(sid))
            except Exception as exc:  # noqa: BLE001
                log.debug(
                    "fingpt_history_org_fallback",
                    session_id=sid,
                    error_type=type(exc).__name__,
                )
        else:
            try:
                return dict(self.get_history_store().get_organization(sid))
            except HarnessRuntimeError:
                pass
        return {
            "pinned": bool(row.get("pinned", False)),
            "archived": bool(row.get("archived", False)),
            "folder_id": row.get("folder_id"),
        }

    def detail(self, sid: str) -> dict[str, Any]:
        self._check_access()
        row = self._assert_external_session_row(sid)
        session_root = self.store.directory(sid)
        ws = self._workspace(sid)
        ledger = self.ledgers.load(sid, session_root)
        active = self._active_turns.get(sid)
        active_turn_id = active.turn_id if active and not active.task.done() else None
        all_files, input_files, artifact_files = ws.list_partitioned_files()
        user_notes = self.notes.load(sid, session_root)
        ai_notes = project_ai_notes(ledger, ws, artifact_files=artifact_files)
        todo_progress = parse_workspace_todo(ws, all_files=all_files)
        todo_tree = (
            todo_progress.get("tree", [])
            if isinstance(todo_progress, dict) and isinstance(todo_progress.get("tree"), list)
            else []
        )
        ai_note_groups = project_ai_note_groups(
            ledger,
            ws,
            artifact_files=artifact_files,
            todo_progress=todo_progress,
        )
        organization = self._session_organization(sid, row)
        mounted_capabilities = self._build_mounted_capabilities(row, ledger)
        has_delivery_channels = has_configured_delivery_channels(self._research_service)
        return project_session_detail(
            row,
            ledger,
            all_files,
            active_turn_id=active_turn_id,
            last_event_seq=self._last_event_seq(sid),
            input_files=input_files,
            artifact_files=artifact_files,
            user_notes=user_notes,
            ai_notes=ai_notes,
            todo_progress=todo_progress,
            todo_tree=todo_tree,
            ai_note_groups=ai_note_groups,
            organization=organization,
            mounted_capabilities=mounted_capabilities,
            has_configured_delivery_channels=has_delivery_channels,
        )

    def list_workspace_files(self, sid: str) -> list[dict[str, Any]]:
        self._check_access()
        self._assert_external_session_row(sid)
        ledger = self.ledgers.load(sid, self.store.directory(sid))
        return apply_file_attributions(
            self._workspace(sid).list_files(),
            ledger.get("file_attributions"),
        )

    def read_workspace_file_preview(self, sid: str, rel_path: str) -> dict[str, Any]:
        self._check_access()
        self._assert_external_session_row(sid)
        return self._workspace(sid).read_preview(rel_path)

    def structured_preview(
        self,
        sid: str,
        rel_path: str,
        *,
        sheet: str | None = None,
        max_rows: int = 200,
        max_cols: int = 50,
    ) -> dict[str, Any]:
        self._check_access()
        self._assert_external_session_row(sid)
        preview = structured_file_preview(
            self._workspace(sid),
            rel_path,
            sheet=sheet,
            max_rows=max_rows,
            max_cols=max_cols,
        )
        if (
            str(preview.get("path") or rel_path).lower().endswith(".chart.json")
            and preview.get("kind") == "text"
            and isinstance(preview.get("text"), str)
            and not preview.get("truncated")
        ):
            parsed_spec: dict[str, Any] | None = None
            try:
                raw_obj = json.loads(preview["text"])
                if isinstance(raw_obj, dict):
                    try:
                        from . import chart_spec as chart_spec_mod  # type: ignore[attr-defined]

                        normalizer = getattr(
                            chart_spec_mod, "validate_chart_spec", None
                        ) or getattr(chart_spec_mod, "normalize_chart_spec", None)
                        parsed_spec = normalizer(raw_obj) if callable(normalizer) else raw_obj
                    except Exception:  # noqa: BLE001
                        parsed_spec = raw_obj
            except ValueError:
                parsed_spec = None
            preview = {
                **preview,
                "kind": "chart",
                "preview_kind": "chart_json",
                "chart_spec": parsed_spec,
            }
        return preview

    def upload_files(self, sid: str, files: list[tuple[str, bytes]]) -> dict[str, Any]:
        self._check_access()
        self._assert_external_session_row(sid)
        if not files:
            raise HarnessRuntimeError("请至少选择一个上传文件", "empty_upload", 422)
        if len(files) > MAX_UPLOAD_FILES:
            raise HarnessRuntimeError(
                f"单次最多上传 {MAX_UPLOAD_FILES} 个文件", "upload_count_limit", 422
            )
        ws = self._workspace(sid)
        uploaded: list[dict[str, Any]] = []
        for filename, content in files:
            item = ws.save_upload(filename, content)
            uploaded.append(item)
            self._publish(sid, "workspace_file", item)
        self._publish_snapshot(sid)
        return {"uploaded": uploaded, "input_files": ws.list_input_files()}

    def set_input_included(self, sid: str, rel_path: str, included_in_turn: bool) -> dict[str, Any]:
        self._check_access()
        self._assert_external_session_row(sid)
        ws = self._workspace(sid)
        item = ws.set_input_included(rel_path, included_in_turn)
        self._publish_snapshot(sid)
        return {"item": item, "input_files": ws.list_input_files()}

    def remove_input(self, sid: str, rel_path: str) -> dict[str, Any]:
        self._check_access()
        self._assert_external_session_row(sid)
        ws = self._workspace(sid)
        removed = ws.remove_input(rel_path)
        self._publish_snapshot(sid)
        return {"removed": removed, "input_files": ws.list_input_files()}

    async def add_library_reference(
        self,
        sid: str,
        *,
        source_type: str,
        source_id: str,
        version: str | None = None,
        title: str | None = None,
        request: Any = None,
        research_service: Any = None,
    ) -> dict[str, Any]:
        self._check_access()
        self._assert_external_session_row(sid)
        ws = self._workspace(sid)
        picker = self.get_library_picker(research_service=research_service)
        frozen = await picker.freeze_reference_to_workspace(
            ws,
            source_type=source_type,
            source_id=source_id,
            version=version,
            title=title,
            request=request,
        )
        item = ws.register_reference_metadata(frozen)
        self._publish(sid, "workspace_file", item)
        self._publish_snapshot(sid)
        return {"item": item, "input_files": ws.list_input_files()}

    def get_notes(self, sid: str) -> dict[str, Any]:
        self._check_access()
        self._assert_external_session_row(sid)
        session_root = self.store.directory(sid)
        ws = self._workspace(sid)
        ledger = self.ledgers.load(sid, session_root)
        all_files, _, artifact_files = ws.list_partitioned_files()
        todo_progress = parse_workspace_todo(ws, all_files=all_files)
        todo_tree = (
            todo_progress.get("tree", [])
            if isinstance(todo_progress, dict) and isinstance(todo_progress.get("tree"), list)
            else []
        )
        return {
            "user_notes": self.notes.load(sid, session_root),
            "ai_notes": project_ai_notes(ledger, ws, artifact_files=artifact_files),
            "todo_progress": todo_progress,
            "todo_tree": todo_tree,
            "ai_note_groups": project_ai_note_groups(
                ledger, ws, artifact_files=artifact_files, todo_progress=todo_progress
            ),
        }

    def update_notes(
        self,
        sid: str,
        *,
        content: str | None = None,
        inject_to_context: bool | None = None,
    ) -> dict[str, Any]:
        self._check_access()
        self._assert_external_session_row(sid)
        session_root = self.store.directory(sid)
        user_notes = self.notes.save(
            sid,
            session_root,
            content=content,
            inject_to_context=inject_to_context,
        )
        ws = self._workspace(sid)
        ledger = self.ledgers.load(sid, session_root)
        all_files, _, artifact_files = ws.list_partitioned_files()
        todo_progress = parse_workspace_todo(ws, all_files=all_files)
        todo_tree = (
            todo_progress.get("tree", [])
            if isinstance(todo_progress, dict) and isinstance(todo_progress.get("tree"), list)
            else []
        )
        self._publish_snapshot(sid)
        return {
            "user_notes": user_notes,
            "ai_notes": project_ai_notes(ledger, ws, artifact_files=artifact_files),
            "todo_progress": todo_progress,
            "todo_tree": todo_tree,
            "ai_note_groups": project_ai_note_groups(
                ledger, ws, artifact_files=artifact_files, todo_progress=todo_progress
            ),
        }

    def append_note_excerpt(
        self,
        sid: str,
        *,
        text: str,
        source_label: str | None = None,
        source_id: str | None = None,
    ) -> dict[str, Any]:
        self._check_access()
        self._assert_external_session_row(sid)
        session_root = self.store.directory(sid)
        user_notes = self.notes.append_excerpt(
            sid,
            session_root,
            text=text,
            source_label=source_label,
            source_id=source_id,
        )
        ws = self._workspace(sid)
        ledger = self.ledgers.load(sid, session_root)
        all_files, _, artifact_files = ws.list_partitioned_files()
        todo_progress = parse_workspace_todo(ws, all_files=all_files)
        todo_tree = (
            todo_progress.get("tree", [])
            if isinstance(todo_progress, dict) and isinstance(todo_progress.get("tree"), list)
            else []
        )
        self._publish_snapshot(sid)
        return {
            "user_notes": user_notes,
            "ai_notes": project_ai_notes(ledger, ws, artifact_files=artifact_files),
            "todo_progress": todo_progress,
            "todo_tree": todo_tree,
            "ai_note_groups": project_ai_note_groups(
                ledger, ws, artifact_files=artifact_files, todo_progress=todo_progress
            ),
        }

    def export_notes(self, sid: str, *, fmt: str = "md") -> tuple[bytes, str, str]:
        self._check_access()
        row = self._assert_external_session_row(sid)
        session_root = self.store.directory(sid)
        user_notes = self.notes.load(sid, session_root)
        return export_user_notes(
            str(row.get("title") or "研究笔记"),
            user_notes,
            fmt="docx" if fmt == "docx" else "md",
        )

    def resolve_workspace_file(self, sid: str, rel_path: str) -> Path:
        self._check_access()
        self._assert_external_session_row(sid)
        return self._workspace(sid).resolve_safe_path(rel_path, must_exist=True)

    def record_mcp_datahub_call(
        self,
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
        self._check_access()
        self._assert_external_session_row(sid)
        session_root = self.store.directory(sid)
        ledger = self.ledgers.load(sid, session_root)
        for prior_turn in ledger.get("turns", []):
            if isinstance(prior_turn, dict) and prior_turn.get("status") == "running":
                prior_turn["status"] = "cancelled"
        for prior_msg in ledger.get("messages", []):
            if isinstance(prior_msg, dict) and prior_msg.get("streaming"):
                prior_msg["streaming"] = False

        inner_tool, inner_args = unwrap_tool_call(tool_name, arguments)
        skill_id, skill_name = extract_skill_identity(inner_tool, inner_args, result)
        if skill_id and not skill_name:
            skill_name = self._lookup_skill_name(skill_id)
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
        self.ledgers.save(sid, session_root, ledger)
        for src in extracted:
            self._publish(sid, "source", copy.deepcopy(src))
        self._publish(sid, "tool_call", copy.deepcopy(step))
        self._publish(sid, "timeline", copy.deepcopy(tl_item))
        self._publish_snapshot(sid)
        return extracted

    async def start_turn(
        self,
        sid: str,
        *,
        prompt: str,
        harness_id: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        mode: str | None = None,
        deep_research: bool | None = None,
        plan_first: bool = False,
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
        self._check_access()
        clean_prompt = str(prompt or "").strip()
        if not clean_prompt:
            raise HarnessRuntimeError("问题不能为空", "empty_prompt", 422)

        validated_as_of = validate_as_of_date(as_of)

        row = self._assert_external_session_row(sid)
        existing = self._active_turns.get(sid)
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
            resolve_harness_spec=self._resolve_harness_spec,
        )

        target_harness_id = harness_id or row.get("harness_id") or ""
        target_model = model if model is not None else row.get("model")
        target_effort = (
            reasoning_effort if reasoning_effort is not None else row.get("reasoning_effort")
        )
        spec = self._resolve_harness_spec(
            target_harness_id,
            model=target_model,
            reasoning_effort=target_effort,
            require_ready=True,
        )

        # Validate & attach referenced materials BEFORE switching session to running.
        norm_tickers = normalize_referenced_tickers(referenced_tickers)
        norm_materials = normalize_referenced_materials(referenced_materials)
        norm_inline_tokens = normalize_inline_tokens(inline_tokens)

        session_root = self.store.directory(sid)
        ws = self._workspace(sid)
        attached_materials: list[dict[str, Any]] = []
        if norm_materials:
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
                    req_research = (
                        getattr(req_state, "research", None) if req_state is not None else None
                    )
                    picker = self.get_library_picker(
                        research_service=self._research_service or req_research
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

        policy = mode_permission_policy(effective_mode)
        effective_transport = str(spec.get("effective_transport") or "cli").lower()
        preferred_transport = str(spec.get("preferred_transport") or "auto").lower()
        fallback_adapter: HarnessAdapter | None = None
        if resolved_collab_workers is not None:
            adapter = None
            transport_used = (
                "acp"
                if effective_transport == "acp"
                else ("http" if effective_transport == "http" else "cli")
            )
        elif effective_transport == "acp":
            adapter = AcpAdapter(pool=self.acp_pool)
            transport_used = "acp"
            if preferred_transport == "auto":
                fallback_adapter = self._adapter_factory(spec)
        else:
            adapter = self._adapter_factory(spec)
            transport_used = "http" if effective_transport == "http" else "cli"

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
            row["pinned_skills"] = self._normalize_skill_id_list(pinned_skills)
        effective_as_of = validated_as_of if validated_as_of is not None else row.get("as_of")
        if row.get("title") in {"", "外置 Harness 研究", "新研究会话"}:
            row["title"] = clean_prompt.splitlines()[0][:60]
        row["status"] = "running"
        row["updated_at"] = time.time()
        self.store.save()

        session_pinned = self._normalize_skill_id_list(row.get("pinned_skills"))
        turn_selected = self._normalize_skill_id_list(selected_skills)
        combined_skill_ids = self._normalize_skill_id_list([*session_pinned, *turn_selected])
        pinned_set = set(session_pinned)
        resolved_skills = self._resolve_skill_records(combined_skill_ids)
        skill_contract_sections: list[str] = []
        active_skills_meta: list[dict[str, Any]] = []
        for sk in resolved_skills:
            synced_assets = ws.sync_skill_assets(sk["id"], sk["files"]) if sk.get("files") else []
            active_skills_meta.append(
                {
                    "id": sk["id"],
                    "name": sk["name"],
                    "pinned": sk["id"] in pinned_set,
                    "source": "explicit",
                    "asset_paths": [a["path"] for a in synced_assets],
                }
            )
            sec_lines = [f"### 显式投研技能：{sk['name']} ({sk['id']})"]
            if sk.get("instructions"):
                sec_lines.append(sk["instructions"][:12000])
            if synced_assets:
                asset_list = "\n".join(
                    f"- `{a['path']}` ({a['size_bytes']} bytes)" for a in synced_assets
                )
                sec_lines.append(
                    f"配套只读参考文件（已映射至当前会话工作区，可直接读取）：\n{asset_list}"
                )
            skill_contract_sections.append("\n".join(sec_lines))
        explicit_skills_block = (
            "【本轮用户显式指定的投研技能契约 — 请严格遵循以下框架与口径】\n\n"
            + "\n\n".join(skill_contract_sections)
            if skill_contract_sections
            else ""
        )

        workspace_files, _, _ = ws.list_partitioned_files()
        included_inputs = ws.included_input_files()
        persisted_notes = self.notes.load(sid, session_root)
        effective_work_notes: str | None = None
        if include_work_notes and work_notes and work_notes.strip():
            effective_work_notes = work_notes.strip()
        elif (
            persisted_notes.get("inject_to_context")
            and str(persisted_notes.get("content") or "").strip()
        ):
            effective_work_notes = str(persisted_notes["content"]).strip()

        ledger = self.ledgers.load(sid, session_root)

        turn_id = f"turn-{uuid4().hex[:12]}"
        now = time.time()

        # Decide same-harness native resume vs cross-harness Host context handoff.
        last_harness_id = ledger.get("last_executed_harness_id")
        native_map = ledger.get("native_sessions") or {}
        candidate_native_id = native_map.get(spec["id"])
        has_prior_turns = bool(ledger.get("turns"))
        acp_pool_alive = transport_used == "acp" and self.acp_pool.has_alive((sid, spec["id"]))

        if (
            resolved_collab_workers is None
            and adapter is not None
            and not force_handoff
            and last_harness_id == spec["id"]
            and (
                acp_pool_alive
                or (isinstance(candidate_native_id, str) and candidate_native_id.strip())
            )
            and adapter.supports_native_resume
        ):
            resume_session_id: str | None = (
                candidate_native_id.strip()
                if isinstance(candidate_native_id, str) and candidate_native_id.strip()
                else None
            )
            resumed_native = True
            handoff_applied = False
            resume_parts: list[str] = []
            if included_inputs:
                resume_parts.append(build_included_inputs_manifest(included_inputs))
            if effective_work_notes:
                resume_parts.append(
                    f"【用户研究笔记（本轮参考上下文）】\n{effective_work_notes[:4000]}"
                )
            resume_parts.append(f"【用户问题】\n{clean_prompt}" if resume_parts else clean_prompt)
            composed_prompt = "\n\n".join(resume_parts)
        elif force_handoff or has_prior_turns:
            resume_session_id = None
            resumed_native = False
            handoff_applied = True
            effective_steering = (
                steering_prefix.strip() if steering_prefix and steering_prefix.strip() else ""
            )
            if not effective_steering:
                prior_turns = [t for t in (ledger.get("turns") or []) if isinstance(t, dict)]
                if prior_turns and str(prior_turns[-1].get("status") or "") in {
                    "cancelled",
                    "failed",
                }:
                    todo_progress = parse_workspace_todo(ws, all_files=workspace_files)
                    switched_name = (
                        normalize_harness_display_name(spec.get("name") or spec["id"])
                        if last_harness_id and last_harness_id != spec["id"]
                        else None
                    )
                    effective_steering = build_checkpoint_resume_prefix(
                        ledger,
                        workspace_files,
                        todo_progress=todo_progress,
                        instruction=clean_prompt,
                        switched_harness_name=switched_name,
                    )
            handoff_prompt = build_handoff_prompt(
                ledger,
                workspace_files,
                prompt=clean_prompt,
                work_notes=effective_work_notes,
                as_of=effective_as_of,
                included_inputs=included_inputs,
            )
            composed_prompt = (
                f"{effective_steering}\n\n{handoff_prompt}"
                if effective_steering
                else handoff_prompt
            )
        else:
            resume_session_id = None
            resumed_native = False
            handoff_applied = False
            parts = [clean_prompt]
            if included_inputs:
                parts.insert(0, build_included_inputs_manifest(included_inputs))
            elif workspace_files:
                flist = "\n".join(f"- `{f['path']}`" for f in workspace_files[:30])
                parts.insert(0, f"当前会话工作区文件：\n{flist}")
            if effective_work_notes:
                parts.insert(
                    0, f"【用户研究笔记（本轮参考上下文）】\n{effective_work_notes[:4000]}"
                )
            composed_prompt = "\n\n".join(parts)

        norm_focus_list = normalize_focus_selections(
            focus_selections,
            fallback_single=focus_selection,
        )
        norm_focus = norm_focus_list[0] if norm_focus_list else None
        focus_block = build_focus_selection_block(norm_focus, norm_focus_list)
        tickers_block = build_referenced_tickers_block(norm_tickers)
        materials_block = build_referenced_materials_block(attached_materials)
        prefix_blocks = [b for b in (tickers_block, materials_block, focus_block) if b]
        if prefix_blocks:
            composed_prompt = "\n\n".join([*prefix_blocks, composed_prompt])

        for mat_entry in attached_materials:
            if isinstance(mat_entry.get("workspace_item"), dict):
                self._publish(sid, "workspace_file", copy.deepcopy(mat_entry["workspace_item"]))
            src_doc = append_source(
                ledger,
                turn_id=turn_id,
                source_kind="document",
                title=mat_entry["title"],
                provider=mat_entry["provider"],
                excerpt=f"引用材料：{mat_entry['path']}",
            )
            self._publish(sid, "source", copy.deepcopy(src_doc))

        # Explicit multi-harness Collaboration path
        if resolved_collab_workers is not None:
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
            user_msg_entry: dict[str, Any] = {
                "id": f"user-{turn_id}",
                "turn_id": turn_id,
                "role": "user",
                "text": clean_prompt,
                "created_at": now,
            }
            if norm_focus is not None:
                user_msg_entry["focus_selection"] = copy.deepcopy(norm_focus)
            if norm_focus_list:
                user_msg_entry["focus_selections"] = copy.deepcopy(norm_focus_list)
            if norm_inline_tokens:
                user_msg_entry["inline_tokens"] = copy.deepcopy(norm_inline_tokens)
            if is_steer:
                user_msg_entry["is_steer"] = True
            ledger["messages"].append(user_msg_entry)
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
            self.ledgers.save(sid, session_root, ledger)

            task = asyncio.create_task(
                run_collaboration_turn(
                    self,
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
            self._active_turns[sid] = _ActiveTurn(
                session_id=sid,
                turn_id=turn_id,
                harness_id=spec["id"],
                adapter=None,
                task=task,
            )
            detail_snapshot = self._publish_snapshot(sid)
            self._publish(sid, "turn_meta", copy.deepcopy(turn_meta))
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

        # Confirmed `/plan` outline deterministic parallel execution (default when deep_research=True)
        norm_outline = normalize_confirmed_outline(confirmed_outline)
        if (
            norm_outline is not None
            and effective_deep
            and not plan_first
            and len(partition_outline_chapters(norm_outline["chapters"])[0]) >= 2
        ):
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
            user_msg_entry = {
                "id": f"user-{turn_id}",
                "turn_id": turn_id,
                "role": "user",
                "text": clean_prompt,
                "created_at": now,
            }
            if norm_inline_tokens:
                user_msg_entry["inline_tokens"] = copy.deepcopy(norm_inline_tokens)
            if is_steer:
                user_msg_entry["is_steer"] = True
            ledger["messages"].append(user_msg_entry)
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
            self.ledgers.save(sid, session_root, ledger)

            task = asyncio.create_task(
                run_confirmed_outline_turn(
                    self,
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
                    max_concurrency=MAX_CONCURRENT_SUBAGENTS,
                ),
                name=f"fingpt-outline-{sid[:8]}-{turn_id}",
            )
            self._active_turns[sid] = _ActiveTurn(
                session_id=sid,
                turn_id=turn_id,
                harness_id=spec["id"],
                adapter=None,
                task=task,
            )
            detail_snapshot = self._publish_snapshot(sid)
            self._publish(sid, "turn_meta", copy.deepcopy(turn_meta))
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

        # If structured confirmed_outline was sent with deep_research=False (or 1 chapter),
        # expand it into composed_prompt for the single agent while keeping user bubble compact.
        if norm_outline is not None:
            spec_map = {
                str(sp.get("title") or "").strip(): sp
                for sp in (norm_outline.get("chapter_specs") or [])
                if isinstance(sp, dict) and str(sp.get("title") or "").strip()
            }
            chapter_lines: list[str] = []
            for i, c in enumerate(norm_outline["chapters"]):
                spec_txt = format_chapter_spec_directives(spec_map.get(c))
                if spec_txt:
                    chapter_lines.append(f"{i + 1}. {c}\n{spec_txt}")
                else:
                    chapter_lines.append(f"{i + 1}. {c}")
            numbered = "\n".join(chapter_lines)
            note_txt = norm_outline.get("supplement_note") or ""
            outline_instruction = (
                f"请严格按以下确认后的研究提纲逐项展开研究：\n{numbered}\n\n补充要求与确认说明：\n{note_txt}"
                if note_txt
                else f"请严格按以下确认后的研究提纲逐项展开研究：\n{numbered}"
            )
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
        if not silent_user_message:
            user_msg_entry: dict[str, Any] = {
                "id": f"user-{turn_id}",
                "turn_id": turn_id,
                "role": "user",
                "text": clean_prompt,
                "created_at": now,
            }
            if norm_focus is not None:
                user_msg_entry["focus_selection"] = copy.deepcopy(norm_focus)
            if norm_focus_list:
                user_msg_entry["focus_selections"] = copy.deepcopy(norm_focus_list)
            if norm_inline_tokens:
                user_msg_entry["inline_tokens"] = copy.deepcopy(norm_inline_tokens)
            if is_steer:
                user_msg_entry["is_steer"] = True
            ledger["messages"].append(user_msg_entry)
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
        self.ledgers.save(sid, session_root, ledger)

        mcp_config = self.mcp_bridge.prepare_turn_config(
            session_root=session_root,
            session_id=sid,
            turn_id=turn_id,
            harness_id=spec["id"],
            as_of=effective_as_of,
            allow_subagents=True,
        )
        dynamic_subagents = TurnSubagentSession(
            self,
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
        self._register_turn_subagents(turn_id, dynamic_subagents)

        ctx = AdapterContext(
            session_id=sid,
            turn_id=turn_id,
            harness_id=spec["id"],
            harness_name=spec.get("name") or spec["id"],
            adapter_type=spec["adapter_type"],
            model=spec["effective_model"],
            reasoning_effort=spec["effective_reasoning_effort"],
            mode=effective_mode,
            prompt=composed_prompt,
            system_instructions=system_instructions,
            workspace_dir=ws.root,
            policy=policy,
            mcp_config=mcp_config,
            resume_session_id=resume_session_id,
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
            preferred_transport=preferred_transport,
            effective_transport=effective_transport,
            acp_command=str(spec.get("acp_command") or ""),
            acp_args=list(spec.get("acp_args") or []),
            resolved_acp_command=str(spec.get("resolved_acp_command") or ""),
            headers=dict(spec.get("headers") or {}),
            auth_token=spec.get("auth_token"),
            timeout_seconds=float(spec.get("timeout_seconds") or 600.0),
            stop_grace_seconds=self.stop_grace_seconds,
        )

        assert adapter is not None
        task = asyncio.create_task(
            self._run_turn(
                sid,
                turn_id,
                adapter,
                ctx,
                turn_meta,
                fallback_adapter=fallback_adapter,
            ),
            name=f"fingpt-harness-{sid[:8]}-{turn_id}",
        )
        self._active_turns[sid] = _ActiveTurn(
            session_id=sid,
            turn_id=turn_id,
            harness_id=spec["id"],
            adapter=adapter,
            task=task,
        )

        detail_snapshot = self._publish_snapshot(sid)
        self._publish(sid, "turn_meta", copy.deepcopy(turn_meta))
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

    async def _run_turn(
        self,
        sid: str,
        turn_id: str,
        adapter: HarnessAdapter,
        ctx: AdapterContext,
        turn_meta: dict[str, Any],
        *,
        fallback_adapter: HarnessAdapter | None = None,
    ) -> None:
        session_root = self.store.directory(sid)
        ws = self._workspace(sid)
        before_snap = ws.snapshot()
        started_mono = time.monotonic()
        last_persist = started_mono
        answer_chunks: list[str] = []
        final_answer_override: str | None = None
        token_usage = empty_token_usage()
        had_error = False
        error_message: str | None = None
        final_status = "completed"
        emitted_visible_output = False

        def _assistant_msg(ledger: dict[str, Any]) -> dict[str, Any] | None:
            for msg in reversed(ledger["messages"]):
                if msg.get("id") == f"assistant-{turn_id}":
                    return msg
            return None

        def _update_turn_record(ledger: dict[str, Any]) -> None:
            for entry in reversed(ledger["turns"]):
                if entry.get("turn_id") == turn_id:
                    entry.update(turn_meta)
                    return

        def _scan_workspace_diff(ledger: dict[str, Any]) -> None:
            nonlocal before_snap
            changed = ws.diff_since(before_snap)
            if not changed:
                return
            before_snap = ws.snapshot()
            ledger["workspace_files"] = ws.list_files()
            for item in changed:
                self._publish(sid, "workspace_file", item)

        async def _consume(active_adapter: HarnessAdapter) -> None:
            nonlocal last_persist, final_answer_override, token_usage, had_error, error_message, emitted_visible_output
            async for ev in active_adapter.stream_turn(ctx):
                kind = ev.kind
                data = ev.data

                if kind == "answer_delta":
                    chunk = str(data.get("text") or "")
                    if chunk:
                        emitted_visible_output = True
                        answer_chunks.append(chunk)
                        self._publish(sid, "delta", {"turn_id": turn_id, "text": chunk})
                        now_mono = time.monotonic()
                        if now_mono - last_persist >= 0.3:
                            ledger = self.ledgers.load(sid, session_root)
                            msg = _assistant_msg(ledger)
                            if msg is not None:
                                msg["text"] = "".join(answer_chunks)
                            self.ledgers.save(sid, session_root, ledger)
                            last_persist = now_mono
                    continue

                # Reload latest ledger per discrete event so concurrent dynamic subagents'
                # steps, sources, file attributions, and collaboration_meta are never overwritten.
                ledger = self.ledgers.load(sid, session_root)
                dirty = False

                if kind == "native_session":
                    native_sid = str(data.get("session_id") or "").strip()
                    if native_sid:
                        ledger.setdefault("native_sessions", {})[ctx.harness_id] = native_sid
                        dirty = True

                elif kind == "plan":
                    items = normalize_plan_items(data.get("items"), turn_id=turn_id)
                    if items:
                        emitted_visible_output = True
                        # Keep prior turns' plans untouched; replace current turn's plan snapshot.
                        ledger["plan"] = [
                            p for p in ledger.get("plan", []) if p.get("turn_id") != turn_id
                        ] + items
                        self._publish(sid, "plan", {"turn_id": turn_id, "items": items})
                        self.ledgers.save(sid, session_root, ledger)
                        last_persist = time.monotonic()
                        self._publish_snapshot(sid)
                        continue

                elif kind in {"narration", "narration_delta"}:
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
                        )
                        dirty = True
                        self._publish(sid, "narration", copy.deepcopy(tl_item))
                        self._publish(sid, "timeline", copy.deepcopy(tl_item))

                elif kind in {"compaction", "system_milestone"}:
                    emitted_visible_output = True
                    m_kind = (
                        "compaction"
                        if kind == "compaction"
                        else str(data.get("kind") or "compaction")
                    )
                    m_summary = str(
                        data.get("summary") or data.get("text") or "上下文已压缩"
                    ).strip()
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
                    self._publish(sid, "timeline", copy.deepcopy(tl_item))

                elif kind in {"thinking", "thinking_delta"}:
                    emitted_visible_output = True
                    thinking_text = str(data.get("text") or "").strip()
                    step_id = str(data.get("id") or f"thinking-{turn_id}")
                    step = upsert_step(
                        ledger,
                        step_id=step_id,
                        turn_id=turn_id,
                        kind="thinking",
                        title=str(data.get("title") or "思考过程"),
                        status=(
                            "running"
                            if kind == "thinking_delta"
                            else str(data.get("status") or "completed")
                        ),
                        summary=thinking_text,
                    )
                    dirty = True
                    self._publish(sid, "thinking", copy.deepcopy(step))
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
                        self._publish(sid, "timeline", copy.deepcopy(tl_item))

                elif kind == "tool_call":
                    emitted_visible_output = True
                    raw_tool = str(data.get("tool_name") or "tool")
                    inner_tool, inner_args = unwrap_tool_call(raw_tool, data.get("arguments"))
                    skill_id, skill_name = extract_skill_identity(inner_tool, inner_args)
                    if skill_id and not skill_name:
                        skill_name = self._lookup_skill_name(skill_id)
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
                    dirty = True
                    self._publish(sid, "tool_call", copy.deepcopy(step))
                    self._publish(sid, "timeline", copy.deepcopy(tl_item))

                elif kind == "tool_result":
                    emitted_visible_output = True
                    raw_tool = str(data.get("tool_name") or "tool")
                    inner_tool, inner_args = unwrap_tool_call(raw_tool, data.get("arguments"))
                    result_val = data.get("result")
                    skill_id, skill_name = extract_skill_identity(
                        inner_tool, inner_args, result_val
                    )
                    if skill_id and not skill_name:
                        skill_name = self._lookup_skill_name(skill_id)
                    if skill_id:
                        ledger.setdefault("auto_skills", {})[skill_id] = skill_name or skill_id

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
                            self._publish(sid, "source", copy.deepcopy(src))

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
                    self._publish(sid, "tool_call", copy.deepcopy(step))
                    self._publish(sid, "timeline", copy.deepcopy(tl_item))
                    if not is_datahub_tool(inner_tool):
                        _scan_workspace_diff(ledger)
                    self.ledgers.save(sid, session_root, ledger)
                    last_persist = time.monotonic()
                    self._publish_snapshot(sid)
                    continue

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
                    )
                    dirty = True
                    self._publish(sid, "source", copy.deepcopy(src))

                elif kind == "workspace_file_hint":
                    _scan_workspace_diff(ledger)
                    dirty = True

                elif kind == "answer_final":
                    text = str(data.get("text") or "")
                    if text:
                        emitted_visible_output = True
                        final_answer_override = text
                        msg = _assistant_msg(ledger)
                        if msg is not None:
                            msg["text"] = text
                        dirty = True
                        if not answer_chunks:
                            self._publish(sid, "delta", {"turn_id": turn_id, "text": text})

                elif kind == "usage":
                    token_usage = merge_token_usage(token_usage, data.get("token_usage"))
                    turn_meta["token_usage"] = copy.deepcopy(token_usage)
                    _update_turn_record(ledger)
                    dirty = True
                    self._publish(sid, "turn_meta", copy.deepcopy(turn_meta))

                elif kind == "error":
                    active_ref = self._active_turns.get(sid)
                    if active_ref is not None and active_ref.cancel_requested:
                        continue
                    had_error = True
                    error_message = str(data.get("message") or "外置 Harness 执行异常")[:1000]
                    upsert_step(
                        ledger,
                        step_id=f"error-{turn_id}",
                        turn_id=turn_id,
                        kind="step",
                        title="执行异常",
                        status="failed",
                        summary=error_message,
                    )
                    dirty = True
                    self._publish(
                        sid,
                        "error",
                        {"turn_id": turn_id, "message": error_message},
                    )

                if dirty:
                    if answer_chunks:
                        msg = _assistant_msg(ledger)
                        if msg is not None and final_answer_override is None:
                            msg["text"] = "".join(answer_chunks)
                    self.ledgers.save(sid, session_root, ledger)
                    last_persist = time.monotonic()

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
                        "fingpt_acp_fallback_to_cli",
                        session_id=sid,
                        turn_id=turn_id,
                        harness_id=ctx.harness_id,
                        reason=str(exc)[:300],
                    )
                    turn_meta["transport_used"] = "cli"
                    ledger_fb = self.ledgers.load(sid, session_root)
                    _update_turn_record(ledger_fb)
                    self.ledgers.save(sid, session_root, ledger_fb)
                    self._publish(sid, "turn_meta", copy.deepcopy(turn_meta))
                    active_ref = self._active_turns.get(sid)
                    if active_ref is not None:
                        active_ref.adapter = fallback_adapter
                    await _consume(fallback_adapter)
                else:
                    raise

            active_ref = self._active_turns.get(sid)
            if active_ref is not None and active_ref.cancel_requested:
                final_status = "cancelled"
            elif had_error:
                final_status = "failed"
            else:
                final_status = "completed"

        except asyncio.CancelledError:
            final_status = "cancelled"
            log.info("fingpt_external_turn_cancelled", session_id=sid, turn_id=turn_id)
        except Exception as exc:  # noqa: BLE001 - background turn boundary
            final_status = "failed"
            error_message = str(exc)[:1000] or type(exc).__name__
            log.warning(
                "fingpt_external_turn_failed",
                session_id=sid,
                turn_id=turn_id,
                error_type=type(exc).__name__,
            )
            ledger_err = self.ledgers.load(sid, session_root)
            upsert_step(
                ledger_err,
                step_id=f"error-{turn_id}",
                turn_id=turn_id,
                kind="step",
                title="执行失败",
                status="failed",
                summary=error_message,
            )
            self.ledgers.save(sid, session_root, ledger_err)
            self._publish(sid, "error", {"turn_id": turn_id, "message": error_message})
        finally:
            if ctx.mcp_config is not None:
                ctx.mcp_config.cleanup()

            # Stop any still-running dynamic subagents BEFORE reloading the final authoritative ledger
            # so all subagent steps, sources, file attributions, and collaboration_meta are preserved.
            sub_session = self._turn_subagents.pop(turn_id, None)
            if sub_session is not None:
                await sub_session.cancel_all()

            ledger = self.ledgers.load(sid, session_root)

            # Scan final workspace artifacts so partial or completed outputs are always preserved.
            _scan_workspace_diff(ledger)
            ledger["workspace_files"] = ws.list_files()

            # Mark unfinished steps cleanly without deleting partial progress.
            for step in ledger["steps"]:
                if step.get("turn_id") == turn_id and step.get("status") == "running":
                    step["status"] = "cancelled" if final_status == "cancelled" else "failed"
            if final_status in {"cancelled", "failed"}:
                for p in ledger["plan"]:
                    if p.get("turn_id") == turn_id and p.get("status") == "in_progress":
                        p["status"] = "failed"

            duration_ms = max(0, int((time.monotonic() - started_mono) * 1000))
            turn_meta["status"] = final_status
            turn_meta["duration_ms"] = duration_ms
            turn_meta["token_usage"] = copy.deepcopy(token_usage)
            if error_message:
                turn_meta["error"] = error_message
            elif final_status == "completed":
                turn_meta.pop("error", None)

            if sub_session is not None:
                cm_dyn = turn_meta.get("collaboration_meta")
                if isinstance(cm_dyn, dict) and cm_dyn.get("branches"):
                    cm_dyn["stage"] = "completed"
                    cm_dyn["synthesis_status"] = (
                        "completed" if final_status == "completed" else final_status
                    )
                    if isinstance(cm_dyn.get("lead"), dict):
                        cm_dyn["lead"]["status"] = final_status
                        cm_dyn["lead"]["elapsed_ms"] = duration_ms
                    turn_meta["collaboration_meta"] = copy.deepcopy(cm_dyn)
                    turn_meta["token_usage"] = sum_token_usage(
                        turn_meta.get("token_usage"), sub_session.total_usage()
                    )

            _update_turn_record(ledger)

            final_text = (
                final_answer_override
                if final_answer_override is not None
                else "".join(answer_chunks)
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
            msg = _assistant_msg(ledger)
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
                    status="completed" if final_status == "completed" else "failed",
                    summary=final_text.splitlines()[0][:200],
                    duration_ms=duration_ms,
                )
                self._publish(sid, "timeline", copy.deepcopy(final_tl))

            if final_status == "completed":
                ledger["last_executed_harness_id"] = ctx.harness_id

            self.ledgers.save(sid, session_root, ledger)
            row = self.store.session(sid)
            row["status"] = final_status
            row["updated_at"] = time.time()
            self.store.save()

            self._active_turns.pop(sid, None)
            self._publish(sid, "turn_meta", copy.deepcopy(turn_meta))
            end_payload = {
                "session_id": sid,
                "turn_id": turn_id,
                "status": final_status,
                "error": error_message,
                "turn_meta": copy.deepcopy(turn_meta),
            }
            self._publish(sid, "turn_end", copy.deepcopy(end_payload))
            self._publish_snapshot(sid)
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
                    await self._maybe_dispatch_completion_notification(
                        session_id=sid,
                        title=str(row.get("title") or "FinGPT 研究会话"),
                        summary=(final_text or error_message or "").strip()[:500],
                        status=final_status,
                        channel_ids=notify_channels,
                        harness_name=str(turn_meta.get("harness_name") or ctx.harness_name),
                        model=str(turn_meta.get("model") or ctx.model),
                    )
            self._publish(sid, "done", copy.deepcopy(end_payload))

    async def _maybe_dispatch_completion_notification(
        self,
        *,
        session_id: str,
        title: str,
        summary: str,
        status: str,
        channel_ids: list[str],
        harness_name: str,
        model: str,
    ) -> None:
        """Fail-safe lazy completion notification dispatcher; never raises or blocks turn completion."""
        if not channel_ids:
            return
        try:
            from . import linkages as linkages_mod

            dispatcher = getattr(linkages_mod, "dispatch_completion_notification", None)
            if not callable(dispatcher):
                svc_cls = getattr(linkages_mod, "FinGPTLinkageService", None)
                dispatcher = (
                    getattr(svc_cls, "dispatch_completion_notification", None)
                    if svc_cls is not None
                    else None
                )
            if not callable(dispatcher):
                log.debug(
                    "fingpt_completion_notify_unavailable",
                    session_id=session_id,
                    channel_count=len(channel_ids),
                )
                return
            await asyncio.wait_for(
                dispatcher(
                    self._research_service,
                    session_id=session_id,
                    title=title,
                    summary=summary,
                    status=status,
                    channel_ids=list(channel_ids),
                    harness_name=harness_name,
                    model=model,
                ),
                timeout=10.0,
            )
        except Exception as exc:  # noqa: BLE001 - notification must never fail turn completion
            log.warning(
                "fingpt_completion_notify_failed",
                session_id=session_id,
                error_type=type(exc).__name__,
            )

    async def start_cross_review(
        self,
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
        self._check_access()
        row = self._assert_external_session_row(sid)
        existing = self._active_turns.get(sid)
        if existing is not None and not existing.task.done():
            raise HarnessRuntimeError("当前会话已有运行中的轮次", "session_busy", 409)

        persp_key, persp_label, persp_focus = normalize_cross_review_perspective(perspective)
        reviewer_spec = self._resolve_harness_spec(
            reviewer_harness_id,
            model=reviewer_model,
            reasoning_effort=reviewer_reasoning_effort,
            require_ready=True,
        )

        session_root = self.store.directory(sid)
        ws = self._workspace(sid)
        ledger = self.ledgers.load(sid, session_root)
        target_turn, target_msg = resolve_cross_review_target(
            ledger,
            target_turn_id=target_turn_id,
        )
        target_report_text = str(target_msg.get("text") or "").strip()

        effective_transport = str(reviewer_spec.get("effective_transport") or "cli").lower()
        preferred_transport = str(reviewer_spec.get("preferred_transport") or "auto").lower()
        fallback_adapter: HarnessAdapter | None = None
        if effective_transport == "acp":
            adapter: HarnessAdapter = AcpAdapter(pool=self.acp_pool)
            transport_used = "acp"
            if preferred_transport == "auto":
                fallback_adapter = self._adapter_factory(reviewer_spec)
        else:
            adapter = self._adapter_factory(reviewer_spec)
            transport_used = "http" if effective_transport == "http" else "cli"

        turn_id = f"review-{uuid4().hex[:12]}"
        review_artifact_dir = f"artifacts/review/{turn_id}"
        ws.ensure_artifact_subdir(review_artifact_dir)

        reviewer_name = normalize_harness_display_name(
            reviewer_spec.get("name") or reviewer_spec["id"]
        )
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
        self.ledgers.save(sid, session_root, ledger)

        # Keep row["harness_id"] / row["model"] intact so primary session binding is never overwritten.
        row["status"] = "running"
        row["updated_at"] = now
        self.store.save()

        mcp_config = self.mcp_bridge.prepare_turn_config(
            session_root=session_root,
            session_id=sid,
            turn_id=turn_id,
            harness_id=reviewer_spec["id"],
            as_of=effective_as_of,
        )
        ctx = AdapterContext(
            session_id=sid,
            turn_id=turn_id,
            harness_id=reviewer_spec["id"],
            harness_name=reviewer_name,
            adapter_type=reviewer_spec["adapter_type"],
            model=reviewer_spec["effective_model"],
            reasoning_effort=reviewer_spec["effective_reasoning_effort"],
            mode="deep",
            prompt=review_prompt,
            system_instructions=review_instructions,
            workspace_dir=ws.root,
            policy=mode_permission_policy("deep"),
            mcp_config=mcp_config,
            resume_session_id=None,
            command=str(reviewer_spec.get("command") or ""),
            executable_path=str(reviewer_spec.get("executable_path") or ""),
            args=list(reviewer_spec.get("args") or []),
            input_mode=str(reviewer_spec.get("input_mode") or "stdin"),
            model_flag=(
                str(reviewer_spec["model_flag"])
                if "model_flag" in reviewer_spec and reviewer_spec["model_flag"] is not None
                else "--model"
            ),
            endpoint_url=str(reviewer_spec.get("endpoint_url") or ""),
            transport=str(reviewer_spec.get("transport") or "cli"),
            preferred_transport=preferred_transport,
            effective_transport=effective_transport,
            acp_command=str(reviewer_spec.get("acp_command") or ""),
            acp_args=list(reviewer_spec.get("acp_args") or []),
            resolved_acp_command=str(reviewer_spec.get("resolved_acp_command") or ""),
            headers=dict(reviewer_spec.get("headers") or {}),
            auth_token=reviewer_spec.get("auth_token"),
            timeout_seconds=float(reviewer_spec.get("timeout_seconds") or 600.0),
            stop_grace_seconds=self.stop_grace_seconds,
        )

        # Capture watermark BEFORE publishing turn_meta so SSE first packet is turn_meta.
        start_after_seq = self._last_event_seq(sid)
        self._publish(sid, "turn_meta", copy.deepcopy(turn_meta))
        self._publish(sid, "timeline", copy.deepcopy(review_milestone))

        task = asyncio.create_task(
            run_cross_review_turn(
                self,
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
        self._active_turns[sid] = _ActiveTurn(
            session_id=sid,
            turn_id=turn_id,
            harness_id=reviewer_spec["id"],
            adapter=adapter,
            task=task,
        )
        self._publish_snapshot(sid)
        log.info(
            "fingpt_cross_review_started",
            session_id=sid,
            turn_id=turn_id,
            target_turn_id=target_turn["turn_id"],
            reviewer_harness_id=reviewer_spec["id"],
            perspective=persp_key,
        )
        return turn_id, start_after_seq

    async def start_branch_rerun(
        self,
        sid: str,
        *,
        branch_id: str,
        turn_id: str | None = None,
        instruction: str | None = None,
        refresh_synthesis: bool = True,
    ) -> tuple[str, int]:
        """Re-execute a single chapter/worker branch and optionally refresh lead synthesis."""
        self._check_access()
        if sid not in self.store.data.get("sessions", {}):
            raise HarnessRuntimeError("研究会话不存在", "session_not_found", 404)
        row = self._assert_external_session_row(sid)
        existing = self._active_turns.get(sid)
        if existing is not None and not existing.task.done():
            raise HarnessRuntimeError("当前会话已有运行中的轮次", "session_busy", 409)

        session_root = self.store.directory(sid)
        ledger = self.ledgers.load(sid, session_root)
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
        branch_spec = self._resolve_harness_spec(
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
            str(
                lead_meta.get("model_id") or target_turn.get("model") or row.get("model") or ""
            ).strip()
            or None
        )
        lead_spec = self._resolve_harness_spec(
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
        pinned_ids = self._normalize_skill_id_list(row.get("pinned_skills"))
        skill_records = self._resolve_skill_records(pinned_ids)
        explicit_skills_block = ""
        if skill_records:
            ws = self._workspace(sid)
            skill_lines = ["【会话置顶投研技能契约】"]
            for rec in skill_records:
                skill_lines.append(f"### 技能：{rec['name']} (`{rec['id']}`)")
                guide = str(rec.get("guide") or "").strip()
                if guide:
                    skill_lines.append(guide[:4000])
                asset_paths = rec.get("asset_paths") or []
                if asset_paths:
                    rel_list = ", ".join(f"`{p}`" for p in asset_paths[:10])
                    skill_lines.append(f"配套参考文件（工作区 `{ws.root}`）：{rel_list}")
            explicit_skills_block = "\n\n".join(skill_lines)

        now = time.time()
        row["status"] = "running"
        row["updated_at"] = now
        self.store.save()

        start_after_seq = self._last_event_seq(sid)
        task = asyncio.create_task(
            run_branch_rerun(
                self,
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
        self._active_turns[sid] = _ActiveTurn(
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

    async def stop_turn(self, sid: str) -> dict[str, Any]:
        """Stop active turn cleanly (SIGTERM -> SIGKILL all process groups) while preserving partial artifacts."""
        self._check_access()
        self._assert_external_session_row(sid)
        active = self._active_turns.get(sid)
        if active is None or active.task.done():
            snap = self.detail(sid)
            return {
                "session_id": sid,
                "stopped": False,
                "status": snap["status"],
                "session": snap,
            }

        active.cancel_requested = True
        sub_session = self._turn_subagents.get(active.turn_id)
        if sub_session is not None:
            await sub_session.cancel_all()
        adapters = active.all_adapters()
        if adapters:
            await asyncio.gather(
                *(ad.stop(grace_seconds=self.stop_grace_seconds) for ad in adapters),
                return_exceptions=True,
            )
        for sub_task in list(active.sub_tasks):
            if not sub_task.done():
                sub_task.cancel()
        if not active.task.done():
            active.task.cancel()
        try:
            await asyncio.wait_for(
                asyncio.shield(active.task), timeout=self.stop_grace_seconds + 3.0
            )
        except (asyncio.CancelledError, TimeoutError):
            pass

        snap = self.detail(sid)
        return {
            "session_id": sid,
            "stopped": True,
            "status": snap["status"],
            "session": snap,
        }

    async def steer_turn(
        self,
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
        self._check_access()
        self._assert_external_session_row(sid)
        clean_instruction = str(instruction or "").strip()
        if not clean_instruction:
            raise HarnessRuntimeError("纠偏指令不能为空", "empty_steer_instruction", 422)
        validated_as_of = validate_as_of_date(as_of)

        prev_active = self._active_turns.get(sid)
        interrupted_turn_id = (
            prev_active.turn_id if prev_active is not None and not prev_active.task.done() else None
        )
        if interrupted_turn_id is not None:
            await self.stop_turn(sid)

        ws = self._workspace(sid)
        if selected_input_files is not None:
            selected_set = {str(p).strip() for p in selected_input_files if str(p).strip()}
            for item in ws.list_input_files():
                rel = str(item.get("path") or "")
                want = rel in selected_set
                if bool(item.get("included_in_turn", True)) != want:
                    ws.set_input_included(rel, want)

        session_root = self.store.directory(sid)
        ledger = self.ledgers.load(sid, session_root)
        for prior_turn in ledger.get("turns", []):
            if isinstance(prior_turn, dict) and prior_turn.get("status") == "running":
                prior_turn["status"] = "cancelled"
        for prior_msg in ledger.get("messages", []):
            if isinstance(prior_msg, dict) and prior_msg.get("streaming"):
                prior_msg["streaming"] = False

        # Capture replay watermark before emitting the steered step and starting the new turn.
        start_after_seq = self._last_event_seq(sid)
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
        self.ledgers.save(sid, session_root, ledger)
        self._publish(
            sid,
            "steered",
            {
                "session_id": sid,
                "interrupted_turn_id": interrupted_turn_id,
                "instruction": clean_instruction,
                "step": copy.deepcopy(steered_step),
            },
        )
        self._publish(sid, "timeline", copy.deepcopy(steered_tl))

        # Build concise steering notice referencing preserved partial steps/files.
        partial_steps = [
            s
            for s in ledger.get("steps", [])
            if isinstance(s, dict)
            and interrupted_turn_id
            and s.get("turn_id") == interrupted_turn_id
            and s.get("kind") != "steered"
        ]
        ws_files = ws.list_files()
        steer_lines = [
            "【用户中途纠偏（Steer）指令】",
            "上一轮执行已被用户主动暂停以调整研究方向，所有已获取的数据来源与工作区文件均完整保留。",
            f"请立即围绕用户最新纠偏要求继续推进：{clean_instruction}",
        ]
        if partial_steps:
            steer_lines.append(
                f"上一轮已完成/进行过 {len(partial_steps)} 项中间步骤，避免重复无效抓取。"
            )
        if ws_files:
            file_preview = "、".join(f"`{f['path']}`" for f in ws_files[:15])
            steer_lines.append(f"当前工作区已保留文件：{file_preview}")

        started = await self.start_turn(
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
            steering_prefix="\n".join(steer_lines),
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

    async def resume_turn(
        self,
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
        self._check_access()
        row = self._assert_external_session_row(sid)
        active = self._active_turns.get(sid)
        if active is not None and not active.task.done():
            raise HarnessRuntimeError("当前会话仍在运行中，无需断点续跑", "session_busy", 409)

        session_root = self.store.directory(sid)
        ws = self._workspace(sid)
        ledger = self.ledgers.load(sid, session_root)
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
        target_spec = self._resolve_harness_spec(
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

        start_after_seq = self._last_event_seq(sid)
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
        self.ledgers.save(sid, session_root, ledger)
        self._publish(sid, "timeline", copy.deepcopy(resume_milestone))

        started = await self.start_turn(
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

    async def stream_session_events(
        self,
        sid: str,
        *,
        after_seq: int = 0,
        turn_id: str | None = None,
        is_disconnected: Callable[[], Any] | None = None,
        heartbeat_seconds: float = 15.0,
    ) -> AsyncIterator[tuple[str, dict[str, Any] | None]]:
        """Replay buffered events (seq > after_seq) and stream live events until turn completion."""
        self._check_access()
        self._assert_external_session_row(sid)
        watermark = max(0, int(after_seq))
        target_tid = str(turn_id).strip() if turn_id else None

        def _matches_turn(event_name: str, payload: dict[str, Any]) -> bool:
            if not target_tid:
                return True
            if event_name in {"steered", "snapshot"}:
                return True
            ev_tid = payload.get("turn_id")
            if ev_tid is None:
                return True
            return str(ev_tid) == target_tid

        # Subscribe BEFORE reading the ring buffer so no live events are missed across the handoff.
        queue: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue(maxsize=512)
        self._subscribers.setdefault(sid, set()).add(queue)
        try:
            stream = self._event_streams.get(sid)
            buffered = list(stream.events) if stream is not None else []
            last_yielded_seq = watermark
            saw_terminal = False

            for ev_seq, event_name, payload in buffered:
                if ev_seq <= watermark:
                    continue
                if not _matches_turn(event_name, payload):
                    continue
                last_yielded_seq = ev_seq
                yield (event_name, payload)
                if event_name == "done":
                    saw_terminal = True

            active = self._active_turns.get(sid)
            is_target_running = (
                active is not None
                and not active.task.done()
                and (not target_tid or active.turn_id == target_tid)
            )
            if not is_target_running:
                if not saw_terminal:
                    snap = self.detail(sid)
                    turns = snap.get("turns") or []
                    latest_meta = None
                    if target_tid:
                        latest_meta = next(
                            (t for t in reversed(turns) if t.get("turn_id") == target_tid), None
                        )
                    elif turns:
                        latest_meta = turns[-1]
                    final_seq = self._last_event_seq(sid)
                    if latest_meta is not None:
                        yield (
                            "turn_meta",
                            {**copy.deepcopy(latest_meta), "session_id": sid, "seq": final_seq},
                        )
                    yield (
                        "done",
                        {
                            "session_id": sid,
                            "turn_id": target_tid
                            or (
                                latest_meta.get("turn_id")
                                if isinstance(latest_meta, dict)
                                else None
                            ),
                            "status": snap.get("status") or "idle",
                            "turn_meta": copy.deepcopy(latest_meta),
                            "seq": final_seq,
                            "replayed": True,
                        },
                    )
                return

            while True:
                if is_disconnected is not None and await is_disconnected():
                    break
                try:
                    event_name, payload = await asyncio.wait_for(
                        queue.get(),
                        timeout=heartbeat_seconds,
                    )
                except TimeoutError:
                    yield ("heartbeat", None)
                    cur_active = self._active_turns.get(sid)
                    if cur_active is None or cur_active.task.done():
                        break
                    continue

                ev_seq = int(payload.get("seq") or 0)
                if ev_seq and ev_seq <= last_yielded_seq:
                    continue
                if not _matches_turn(event_name, payload):
                    continue
                if ev_seq:
                    last_yielded_seq = ev_seq
                yield (event_name, payload)
                if event_name == "done":
                    break
        finally:
            subs = self._subscribers.get(sid)
            if subs is not None:
                subs.discard(queue)
                if not subs:
                    self._subscribers.pop(sid, None)

    async def subscribe_events(
        self,
        sid: str,
        *,
        is_disconnected: Callable[[], Any] | None = None,
        heartbeat_seconds: float = 15.0,
    ) -> AsyncIterator[tuple[str, dict[str, Any] | None]]:
        """Async generator yielding ('snapshot', detail), granular events, or ('heartbeat', None)."""
        self._check_access()
        self._assert_external_session_row(sid)
        queue: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue(maxsize=256)
        self._subscribers.setdefault(sid, set()).add(queue)
        try:
            yield ("snapshot", self.detail(sid))
            while True:
                if is_disconnected is not None and await is_disconnected():
                    break
                try:
                    event_name, payload = await asyncio.wait_for(
                        queue.get(),
                        timeout=heartbeat_seconds,
                    )
                    yield (event_name, payload)
                except TimeoutError:
                    yield ("heartbeat", None)
        finally:
            subs = self._subscribers.get(sid)
            if subs is not None:
                subs.discard(queue)
                if not subs:
                    self._subscribers.pop(sid, None)

    async def close(self) -> None:
        """Terminate all running external harness subprocess groups cleanly on shutdown."""
        running = list(self._active_turns.values())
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
        self._active_turns.clear()
        multi_dir = getattr(self, "_multi_asset_directory", None)
        if multi_dir is not None:
            await multi_dir.close()
        await self.acp_pool.close_all()
