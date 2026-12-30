"""FinGPT External Harness prompt, instruction, handoff, and AdapterContext builders."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.observability import get_logger

from .adapters import AdapterContext
from .citations import (
    build_authoritative_source_ledger_block,
    build_citation_discipline_rule,
)
from .events import (
    deduplicate_sources,
    normalize_focus_selections,
    normalize_harness_display_name,
)
from .notes import parse_workspace_todo
from .subagents import format_chapter_spec_directives, strip_subtask_number_prefix
from .workspace import ModePermissionPolicy, SessionWorkspace, mode_permission_policy

log = get_logger(__name__)


def build_mode_instructions(
    mode: str,
    *,
    workspace_dir: Path,
    as_of: str | None = None,
    explicit_skills_block: str = "",
    deep_research: bool | None = None,
    plan_first: bool = False,
    compare_mode: bool = False,
    compare_bundle_ready: bool = False,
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

    compare_clause = ""
    if compare_mode:
        if plan_first:
            compare_clause = (
                "\n\n【多标的横向对比工作流（`compare_mode=true`）— 提纲规划要求】\n"
                "- 请在研究提纲中明确涵盖：(1) 统一时间基准与统计口径的标准化横向对比表维度；"
                "(2) 至少一张以基期=100 归一化相对走势或核心指标对比的交互活图（`artifacts/*.chart.json` v2）规划；"
                "(3) 核心分歧归因与风险/配置排序结论。"
            )
        elif compare_bundle_ready:
            compare_clause = (
                "\n\n【多标的横向对比工作流（`compare_mode=true`）— 同口径实证看板已就绪】\n"
                "- 工作台已并行预取所有标的（含跨资产类别、基准叠加与分年度/相关性统计）同区间历史行情与核心指标，并直接在前端顶部对比看板渲染了归一化活图（`artifacts/compare_nav.chart.json`）、分层核心矩阵、分年度收益与相关性矩阵（`artifacts/compare_bundle.json`）。\n"
                "- **请勿重复拉取相同区间的日线 K 线，也不要在正文机械粘贴原始对比大表或重复输出同一张基期=100 走势图**；请直接精炼引用预取实证中的 V2 关键维度展开深度分析：\n"
                "  1. 走势分化与分年度/基准超额归因（结合相对强弱与市场周期轮动）；\n"
                "  2. 风险调整收益与流动性结构（夏普/卡玛、波动率、胜率、相关性与日均成交/资金流）；\n"
                "  3. 估值预期与财务质量（股票聚焦 PE/PB/PS、一致预期前瞻估值与 PEG、经营现金流/收现比与资产负债率；ETF/基金聚焦规模、费率与跟踪标的；大宗商品/跨资产明确币种与单位口径，绝不硬套股票财务指标）；\n"
                "  4. 对预取矩阵中显示为 `--` 的关键缺口按需补充核验（严禁编造），并给出清晰的风险排序与配置结论。"
            )
        else:
            compare_clause = (
                "\n\n【多标的横向对比工作流（`compare_mode=true`）— 必须严格执行】\n"
                "- 标准化横向对比表：围绕核心财务质量、盈利能力、成长性、估值分位（或 ETF/基金的费率、规模、流动性与跟踪误差）输出统一时间基准与口径的横向对比主表，严禁混用口径。\n"
                "- 归一化交互活图：至少产出并内嵌一张符合 RWB v2 契约的交互式活图表（`artifacts/*.chart.json`），优先采用基期=100 归一化相对走势曲线或多维核心指标对比图。\n"
                "- 核心分歧结论与风险排序：提炼标的间最关键的基本面/赔率分歧点，给出明确的风险排序与适用配置结论。"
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
        f"{mode_rules}"
        f"{compare_clause}\n"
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


def build_explicit_skills_contract(
    resolved_skills: list[dict[str, Any]],
    *,
    pinned_set: set[str],
    ws: SessionWorkspace,
) -> tuple[str, list[dict[str, Any]]]:
    """Sync skill companion assets into workspace and format the explicit skills prompt block."""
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
    return explicit_skills_block, active_skills_meta


def build_branch_rerun_skills_block(
    skill_records: list[dict[str, Any]],
    *,
    workspace_root: Path,
) -> str:
    """Format pinned session skills block for branch rerun prompts."""
    if not skill_records:
        return ""
    skill_lines = ["【会话置顶投研技能契约】"]
    for rec in skill_records:
        skill_lines.append(f"### 技能：{rec['name']} (`{rec['id']}`)")
        guide = str(rec.get("guide") or "").strip()
        if guide:
            skill_lines.append(guide[:4000])
        asset_paths = rec.get("asset_paths") or []
        if asset_paths:
            rel_list = ", ".join(f"`{p}`" for p in asset_paths[:10])
            skill_lines.append(f"配套参考文件（工作区 `{workspace_root}`）：{rel_list}")
    return "\n\n".join(skill_lines)


def build_outline_single_agent_instruction(norm_outline: dict[str, Any]) -> str:
    """Format a confirmed `/plan` outline for single-agent execution."""
    spec_map = {
        str(sp.get("title") or "").strip(): sp
        for sp in (norm_outline.get("chapter_specs") or [])
        if isinstance(sp, dict) and str(sp.get("title") or "").strip()
    }
    chapter_lines: list[str] = []
    for i, c in enumerate(norm_outline["chapters"]):
        chap_num = i + 1
        spec = spec_map.get(c)
        sub_lines: list[str] = []
        if isinstance(spec, dict):
            for s_idx, raw_sub in enumerate(spec.get("subtasks") or [], start=1):
                clean_sub = strip_subtask_number_prefix(raw_sub)
                if clean_sub:
                    sub_lines.append(f"  - {chap_num}.{s_idx} {clean_sub}")
        spec_txt = format_chapter_spec_directives(spec)
        block_parts = [f"{chap_num}. {c}"]
        if sub_lines:
            block_parts.append("\n".join(sub_lines))
        if spec_txt:
            block_parts.append(spec_txt)
        chapter_lines.append("\n".join(block_parts))
    numbered = "\n".join(chapter_lines)
    note_txt = norm_outline.get("supplement_note") or ""
    return (
        f"请严格按以下确认后的研究提纲逐项展开研究（含二级子任务清单逐项核验）：\n{numbered}\n\n补充要求与确认说明：\n{note_txt}"
        if note_txt
        else f"请严格按以下确认后的研究提纲逐项展开研究（含二级子任务清单逐项核验）：\n{numbered}"
    )


def build_steer_prefix(
    clean_instruction: str,
    *,
    partial_steps: list[dict[str, Any]],
    workspace_files: list[dict[str, Any]],
) -> str:
    """Build concise mid-run steering notice referencing preserved partial steps and files."""
    steer_lines = [
        "【用户中途纠偏（Steer）指令】",
        "上一轮执行已被用户主动暂停以调整研究方向，所有已获取的数据来源与工作区文件均完整保留。",
        f"请立即围绕用户最新纠偏要求继续推进：{clean_instruction}",
    ]
    if partial_steps:
        steer_lines.append(
            f"上一轮已完成/进行过 {len(partial_steps)} 项中间步骤，避免重复无效抓取。"
        )
    if workspace_files:
        file_preview = "、".join(f"`{f['path']}`" for f in workspace_files[:15])
        steer_lines.append(f"当前工作区已保留文件：{file_preview}")
    return "\n".join(steer_lines)


def compose_turn_prompt(
    *,
    clean_prompt: str,
    ledger: dict[str, Any],
    ws: SessionWorkspace,
    workspace_files: list[dict[str, Any]],
    included_inputs: list[dict[str, Any]],
    effective_work_notes: str | None,
    effective_as_of: str | None,
    spec: dict[str, Any],
    adapter: Any,
    resolved_collab_workers: list[dict[str, Any]] | None,
    acp_pool_alive: bool,
    force_handoff: bool,
    steering_prefix: str | None,
    norm_tickers: list[dict[str, Any]],
    attached_materials: list[dict[str, Any]],
    norm_focus: dict[str, Any] | None,
    norm_focus_list: list[dict[str, Any]],
) -> tuple[str, str | None, bool, bool]:
    """Select native resume vs cross-harness handoff vs fresh prompt and prepend reference blocks."""
    last_harness_id = ledger.get("last_executed_harness_id")
    native_map = ledger.get("native_sessions") or {}
    candidate_native_id = native_map.get(spec["id"])
    has_prior_turns = bool(ledger.get("turns"))

    if (
        resolved_collab_workers is None
        and adapter is not None
        and not force_handoff
        and last_harness_id == spec["id"]
        and (
            acp_pool_alive or (isinstance(candidate_native_id, str) and candidate_native_id.strip())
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
            f"{effective_steering}\n\n{handoff_prompt}" if effective_steering else handoff_prompt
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
            parts.insert(0, f"【用户研究笔记（本轮参考上下文）】\n{effective_work_notes[:4000]}")
        composed_prompt = "\n\n".join(parts)

    focus_block = build_focus_selection_block(norm_focus, norm_focus_list)
    tickers_block = build_referenced_tickers_block(norm_tickers)
    materials_block = build_referenced_materials_block(attached_materials)
    prefix_blocks = [b for b in (tickers_block, materials_block, focus_block) if b]
    if prefix_blocks:
        composed_prompt = "\n\n".join([*prefix_blocks, composed_prompt])

    log.debug(
        "fingpt_turn_prompt_composed",
        harness_id=spec["id"],
        resumed_native=resumed_native,
        handoff_applied=handoff_applied,
        prompt_chars=len(composed_prompt),
    )
    return composed_prompt, resume_session_id, resumed_native, handoff_applied


def build_adapter_context(
    *,
    session_id: str,
    turn_id: str,
    spec: dict[str, Any],
    harness_name: str,
    mode: str,
    prompt: str,
    system_instructions: str,
    workspace_dir: Path,
    policy: ModePermissionPolicy,
    mcp_config: Any,
    resume_session_id: str | None,
    preferred_transport: str,
    effective_transport: str,
    stop_grace_seconds: float,
) -> AdapterContext:
    """Build a normalized AdapterContext from a resolved harness spec."""
    return AdapterContext(
        session_id=session_id,
        turn_id=turn_id,
        harness_id=spec["id"],
        harness_name=harness_name,
        adapter_type=spec["adapter_type"],
        model=spec["effective_model"],
        reasoning_effort=spec["effective_reasoning_effort"],
        mode=mode,
        prompt=prompt,
        system_instructions=system_instructions,
        workspace_dir=workspace_dir,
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
        stop_grace_seconds=stop_grace_seconds,
    )
