"""Unified single-level subagent engine for FinGPT Harness.

Supports two entry points over one bounded-concurrency (default 5) execution kernel:
1. Dynamic MCP tools (`spawn_research_subagent` / `wait_research_subagents`) available to
   lead turns (ordinary chat, `/plan` reconnaissance, and deep-research synthesis gap-checks).
2. Deterministic confirmed-outline parallel execution (`run_confirmed_outline_turn`) where
   research chapters fan out across isolated clean-context subagents and concluding/synthesis
   chapters converge in a fresh lead-agent synthesis pass.

All spawned subagents run strictly at `depth=1` (`allow_subagents=False` on their scoped
`/mcp/harness` bearer token), write artifacts under `artifacts/subagents/<branch_id>/`,
and stream attributed thinking/tool/source events directly into the parent turn ledger.
"""

from __future__ import annotations

import asyncio
import copy
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from core.observability import get_logger

from .adapters import AcpAdapter, AcpHandshakeError, HarnessAdapter
from .citations import (
    build_authoritative_source_ledger_block,
    build_citation_discipline_rule,
    reconcile_report_citations,
)
from .collaboration import _build_adapter_ctx, _make_adapter_for_spec
from .events import (
    HarnessRuntimeError,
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
    normalize_plan_items,
    sum_token_usage,
    unwrap_mcp_error_message,
    unwrap_tool_call,
    upsert_step,
    upsert_timeline_item,
)
from .mcp_bridge import extract_sources_from_tool_result, is_datahub_tool

if TYPE_CHECKING:
    from .orchestrator import FinGPTHarnessOrchestrator

log = get_logger(__name__)

MAX_CONCURRENT_SUBAGENTS = 5
MAX_SUBAGENTS_PER_TURN = 10
DEFAULT_WAIT_TIMEOUT_SECONDS = 45.0
MAX_WAIT_TIMEOUT_SECONDS = 90.0

_SYNTHESIS_CHAPTER_RE = re.compile(
    r"(?:结论|总结|前瞻|展望|投资建议|核心判断|综合判断|综合结论|策略建议|操作建议|最终判断|配置建议|配置排序|情景推演|情景分析|结论与(?:前瞻|建议|展望)|总结与(?:展望|建议)|conclusion|synthesis|outlook|recommendation)",
    re.IGNORECASE,
)

SUBAGENT_MCP_TOOL_NAMES = frozenset({"spawn_research_subagent", "wait_research_subagents"})

SUBAGENT_MCP_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "spawn_research_subagent",
        "description": (
            "异步派发一个独立干净上下文的研究子智能体（单层 depth=1，同轮最多并发 5 路）。"
            "适合多标的横向对比、多维度深度拆解、Plan 模式并行摸底或长文档/财报消化；"
            "简单单点问答无需派发。调用后立刻返回 subagent_id，可连续派发多个再用 wait_research_subagents 等待汇总。"
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["title", "task"],
            "properties": {
                "title": {
                    "type": "string",
                    "minLength": 2,
                    "maxLength": 80,
                    "description": "子智能体简短中文标题（如：事实层：区间回撤与超额拆分、同业估值对比）。",
                },
                "role": {
                    "type": "string",
                    "maxLength": 60,
                    "description": "可选角色定位（如：行情与交易核查、财务质量验算）。",
                },
                "task": {
                    "type": "string",
                    "minLength": 8,
                    "maxLength": 12000,
                    "description": "自包含的子任务说明：明确证券代码、时间区间、核验重点与期望交付产物。",
                },
                "read_only": {
                    "type": "boolean",
                    "default": False,
                    "description": "为 true 时仅执行轻量只读核查（适合 /plan 摸底），不写重型脚本或产物文件。",
                },
            },
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": True,
        },
    },
    {
        "name": "wait_research_subagents",
        "description": (
            "等待本轮派发的子智能体完成并获取结构化结论摘要、落盘产物路径与异常披露。"
            "单次等待最长 90 秒（默认 45 秒）；若返回 done=false 说明仍有子智能体运行中，可再次调用继续等待。"
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "subagent_ids": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1, "maxLength": 120},
                    "maxLength": 12,
                    "description": "待等待的 subagent_id 列表；省略则等待本轮全部已派发子智能体。",
                },
                "wait_all": {
                    "type": "boolean",
                    "default": True,
                    "description": "true 等待全部目标完成；false 任意一个完成即返回。",
                },
                "timeout_seconds": {
                    "type": "number",
                    "minimum": 1,
                    "maximum": MAX_WAIT_TIMEOUT_SECONDS,
                    "default": DEFAULT_WAIT_TIMEOUT_SECONDS,
                    "description": "本次等待上限秒数（1–90，默认 45），避免触发外置 CLI 工具超时。",
                },
            },
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
]


def _slugify_subagent_token(raw: str, fallback: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", str(raw or "").strip().lower()).strip("-")
    return cleaned[:24] or fallback


def is_synthesis_chapter(text: str) -> bool:
    """Return True when an outline chapter represents final synthesis/outlook rather than independent research."""
    clean = str(text or "").strip()
    if not clean:
        return False
    return bool(_SYNTHESIS_CHAPTER_RE.search(clean))


def partition_outline_chapters(chapters: list[str]) -> tuple[list[str], list[str]]:
    """Split confirmed outline chapters into (independent_research_chapters, synthesis_chapters).

    Trailing concluding/outlook chapters (e.g. `结论与前瞻判断`) are routed to the lead
    synthesis pass when at least 2 independent research chapters remain.
    """
    cleaned = [str(c or "").strip() for c in chapters if str(c or "").strip()]
    if len(cleaned) <= 2:
        return cleaned, []
    research: list[str] = []
    synthesis: list[str] = []
    for idx, ch in enumerate(cleaned):
        if idx >= len(cleaned) - 2 and is_synthesis_chapter(ch):
            synthesis.append(ch)
        else:
            research.append(ch)
    if len(research) < 2:
        return cleaned, []
    return research, synthesis


VALID_CHAPTER_DELIVERABLES = frozenset({"xlsx", "chart", "memo"})
SAFE_CHAPTER_SKILL_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,120}$")
_SUBTASK_NUMBER_PREFIX_RE = re.compile(r"^\d+\.\d+(?:\.\d+)*(?:[.．、)）:：\s-]+|\s+)")
CHAPTER_DELIVERABLE_PROMPTS: dict[str, str] = {
    "xlsx": "必须产出结构清晰、含可复核数值/公式的 Excel 底表（`artifacts/...xlsx`）",
    "chart": "必须产出符合 RWB v2 契约的交互式活图表（`artifacts/...chart.json`）并在结论中嵌入",
    "memo": "必须将本专题深度过程笔记与核心证据落盘至 `artifacts/notes/`",
}


def strip_subtask_number_prefix(raw: Any) -> str:
    """Strip an optional leading `1.1 ` / `2.3、` prefix from a subtask label."""
    text = str(raw or "").replace("\r", " ").replace("\n", " ").strip()[:240]
    if not text:
        return ""
    stripped = _SUBTASK_NUMBER_PREFIX_RE.sub("", text).strip()
    return stripped or text


def format_confirmed_outline_todo_markdown(confirmed_outline: dict[str, Any]) -> str:
    """Render a confirmed 2-level outline into `artifacts/todo.md` compatible with `parse_todo_tree`."""
    chapters = [
        str(c or "").strip()
        for c in (confirmed_outline.get("chapters") or [])
        if str(c or "").strip()
    ]
    spec_by_title = {
        str(sp.get("title") or "").strip(): sp
        for sp in (confirmed_outline.get("chapter_specs") or [])
        if isinstance(sp, dict) and str(sp.get("title") or "").strip()
    }
    lines: list[str] = ["# 深度研究任务清单", ""]
    for idx, ch in enumerate(chapters, start=1):
        lines.append(f"- [ ] {idx}. {ch}")
        spec = spec_by_title.get(ch)
        subtasks = spec.get("subtasks") if isinstance(spec, dict) else None
        if isinstance(subtasks, list):
            for s_idx, raw_sub in enumerate(subtasks, start=1):
                clean_sub = strip_subtask_number_prefix(raw_sub)
                if clean_sub:
                    lines.append(f"  - [ ] {idx}.{s_idx} {clean_sub}")
    return "\n".join(lines) + "\n"


def normalize_confirmed_outline(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    """Validate and normalize structured `confirmed_outline` payload from POST /turns."""
    if not isinstance(raw, dict):
        return None
    raw_chapters = raw.get("chapters")
    if not isinstance(raw_chapters, list):
        return None
    chapters: list[str] = []
    for item in raw_chapters[:12]:
        text = str(item or "").strip()
        if text:
            chapters.append(text[:240])
    if not chapters:
        return None
    supplement_note = str(raw.get("supplement_note") or "").strip()[:4000]
    source_turn_id = str(raw.get("source_turn_id") or "").strip()[:120]
    chapter_specs: list[dict[str, Any]] = []
    raw_specs = raw.get("chapter_specs")
    if isinstance(raw_specs, list):
        for spec_raw in raw_specs[:12]:
            if not isinstance(spec_raw, dict):
                continue
            title = str(spec_raw.get("title") or "").strip()[:240]
            if not title:
                continue
            deliverables: list[str] = []
            for d in spec_raw.get("deliverables") or []:
                dk = str(d or "").strip().lower()
                if dk in VALID_CHAPTER_DELIVERABLES and dk not in deliverables:
                    deliverables.append(dk)
            raw_skill_id = str(spec_raw.get("skill_id") or spec_raw.get("skillId") or "").strip()[
                :120
            ]
            skill_id = raw_skill_id if SAFE_CHAPTER_SKILL_ID_RE.match(raw_skill_id) else ""
            skill_name = (
                str(spec_raw.get("skill_name") or spec_raw.get("skillName") or "")
                .replace("\r", " ")
                .replace("\n", " ")
                .strip()[:120]
            )
            subtasks: list[str] = []
            for raw_sub in spec_raw.get("subtasks") or []:
                sub_txt = strip_subtask_number_prefix(raw_sub)
                if sub_txt and sub_txt not in subtasks:
                    subtasks.append(sub_txt)
                    if len(subtasks) >= 12:
                        break
            if deliverables or skill_id or subtasks:
                entry: dict[str, Any] = {
                    "title": title,
                    "deliverables": deliverables,
                    "skill_id": skill_id,
                    "skill_name": skill_name,
                }
                if subtasks:
                    entry["subtasks"] = subtasks
                chapter_specs.append(entry)
    result: dict[str, Any] = {
        "chapters": chapters,
        "supplement_note": supplement_note,
        "source_turn_id": source_turn_id,
    }
    if chapter_specs:
        result["chapter_specs"] = chapter_specs
    return result


def format_chapter_spec_directives(spec: dict[str, Any] | None) -> str:
    """Render explicit per-chapter deliverable and skill perspective directives."""
    if not isinstance(spec, dict):
        return ""
    lines: list[str] = []
    for d in spec.get("deliverables") or []:
        hint = CHAPTER_DELIVERABLE_PROMPTS.get(str(d))
        if hint:
            lines.append(f"- 必出交付物：{hint}")
    skill_id = str(spec.get("skill_id") or "").strip()
    skill_name = str(spec.get("skill_name") or "").strip()
    if skill_id:
        label = f"{skill_name} (`{skill_id}`)" if skill_name else f"`{skill_id}`"
        lines.append(
            f'- 专属分析视角：本章必须以 {label} 方法框架展开，请先调用 `get_skill_guide(skill_id="{skill_id}")` 读取完整方法论并严格贯彻。'
        )
    return "\n".join(lines)


def _build_subagent_system_instructions(
    *,
    workspace_dir: Path,
    branch_id: str,
    title: str,
    role: str,
    artifact_dir: str,
    as_of: str | None,
    explicit_skills_block: str,
    read_only: bool,
    deep_research: bool,
) -> str:
    as_of_clause = (
        f"\n- 历史研究时点约束（PIT as_of）：{as_of}。所有行情、财报与事件分析严禁使用晚于 {as_of} 的未来信息。"
        if as_of
        else ""
    )
    skills_clause = f"\n\n{explicit_skills_block.strip()}" if explicit_skills_block.strip() else ""
    write_clause = (
        "- 本次为轻量只读摸底子智能体（`read_only=true`）：只调用只读 DataHub、知识库、研报库或联网核验关键口径与事实，**不要编写重型脚本或生成大量产物文件**，快速返回结构化核查要点。"
        if read_only
        else (
            f"- 专属产物目录：`{artifact_dir}`（相对工作区根 `{workspace_dir}`）。"
            f"请将你的数据表（`.csv`/`.xlsx`）、脚本（`.py`）、交互活图（`.chart.json`）与本专题精炼结论"
            f"写入 `{artifact_dir}/`（建议主结论写为 `{artifact_dir}/summary.md`），不要修改其他子智能体目录。\n"
            "- 交互活图 `.chart.json` 严格契约（**严禁写 ECharts `option`/`xAxis` 外壳**）：必须使用 RWB v2 顶层结构 "
            '`{"version":2,"type":"line|bar|dual_axis|area|scatter","title":"标题","subtitle":"副标题","x_axis":{"categories":["..."]},"y_axis":{"unit":"%"},"series":[{"name":"系列","data":[1.2,3.4],"badge":"指标"}],"reference_lines":[{"value":0,"label":"参考线","style":"dashed"}],"footnote":"口径"}`（支持多视角 `views`/`default_view`）。'
        )
    )
    depth_clause = (
        "- 深度研究质量标准：所有核心数字必须来自工作台 DataHub / 权威来源并标明口径、区间与计算方式，对关键矛盾点主动做交叉核验。"
        if deep_research
        else "- 保持高效聚焦：直击分配问题，给可验证的数字、事实与简明结论，避免冗余铺垫。"
    )
    return (
        f"你是 Research Workbench FinGPT 的独立金融投研子智能体（`{branch_id}` · {title}），不是代码工程 Agent。\n"
        f"- 角色定位：{role or title}\n"
        "- 身份与输出覆盖规则（最高优先级）：严禁读取宿主用户目录的全局编程规则文件（如 `~/.codex/*`、`~/.claude/*`），"
        "**严禁使用「改了什么 / 结果如何 / 后续注意点」等编程交付三段式模板**；请直接输出专业金融投研章节结论。\n"
        "- 单层执行铁律：你是专责独立上下文的子智能体，**直接调用 DataHub / 知识库 / 研报库 / 技能 / 联网工具完成本专题取证与验算**，禁止再次派生子智能体。\n"
        f"{write_clause}\n"
        f"{depth_clause}\n"
        "- 工具优先级：行情、财报、估值、宏观、公告、研报、情报与 PIT 实证优先调用已挂载的 `rwb-datahub` MCP 具名工具；联网搜索用于公开新闻与海外资料补充；严禁伪造未返回数据。\n"
        "- 「一边执行、一边说明」：每组关键动作之间用 1 句简短中文说明进展。\n"
        "- 聚焦高效边界：严格聚焦你负责的本专题，直接按需调用核心工具取数并落盘，**禁止扫描或读取其他子智能体目录（`artifacts/subagents/*`）或无关系统目录**，避免重复试错。\n"
        "- 最终回答请直接在正文中输出**高密度结构化金融投研分支结论**（核心发现、关键数据表、证据出处与待主智能体核验的边界/缺口），不要只回复文件路径或交付清单。\n"
        f"- 严守工作区边界：仅限 `{workspace_dir}` 内读写，禁止访问宿主仓库源码或系统凭据。"
        f"{as_of_clause}"
        f"{skills_clause}"
    )


@dataclass
class _SubagentHandle:
    subagent_id: str
    branch_id: str
    title: str
    role: str
    task_prompt: str
    read_only: bool
    artifact_dir: str
    summary_file: str
    branch_meta: dict[str, Any]
    task: asyncio.Task[dict[str, Any]] | None = None
    adapter: HarnessAdapter | None = None
    done_event: asyncio.Event = field(default_factory=asyncio.Event)
    seen_step_ids: set[str] = field(default_factory=set)
    full_text: str = ""
    result_payload: dict[str, Any] | None = None


class TurnSubagentSession:
    """Manages all bounded-concurrency single-level subagents spawned within one parent turn."""

    def __init__(
        self,
        orchestrator: FinGPTHarnessOrchestrator,
        *,
        sid: str,
        turn_id: str,
        lead_spec: dict[str, Any],
        turn_meta: dict[str, Any],
        effective_mode: str,
        effective_deep: bool,
        effective_as_of: str | None,
        explicit_skills_block: str,
        dispatch_mode: str = "dynamic_subagents",
        max_concurrency: int = MAX_CONCURRENT_SUBAGENTS,
        max_subagents: int = MAX_SUBAGENTS_PER_TURN,
    ) -> None:
        self.orch = orchestrator
        self.sid = sid
        self.turn_id = turn_id
        self.lead_spec = lead_spec
        self.turn_meta = turn_meta
        self.effective_mode = effective_mode
        self.effective_deep = effective_deep
        self.effective_as_of = effective_as_of
        self.explicit_skills_block = explicit_skills_block
        self.dispatch_mode = dispatch_mode
        self.max_concurrency = max(1, min(MAX_CONCURRENT_SUBAGENTS, int(max_concurrency)))
        self.max_subagents = max(MAX_SUBAGENTS_PER_TURN, int(max_subagents))
        self._sem = asyncio.Semaphore(self.max_concurrency)
        self._handles: dict[str, _SubagentHandle] = {}
        self._order: list[str] = []
        self._seq = 0
        self._cancelled = False
        self._lock = asyncio.Lock()

        self.session_root = self.orch.store.directory(sid)
        self.ws = self.orch._workspace(sid)
        self._known_files: set[str] = {
            str(f.get("path") or "") for f in self.ws.list_files() if f.get("path")
        }

    def _is_cancelled(self) -> bool:
        if self._cancelled:
            return True
        active_ref = self.orch._active_turns.get(self.sid)
        return bool(active_ref is not None and active_ref.cancel_requested)

    def ensure_collaboration_meta(self, *, stage: str = "workers") -> dict[str, Any]:
        """Lazily initialize or return the turn's `collaboration_meta` structure."""
        cm = self.turn_meta.get("collaboration_meta")
        if not isinstance(cm, dict):
            lead_name = normalize_harness_display_name(
                self.lead_spec.get("name") or self.lead_spec["id"]
            )
            cm = {
                "enabled": True,
                "dispatch_mode": self.dispatch_mode,
                "max_concurrency": self.max_concurrency,
                "stage": stage,
                "lead": {
                    "harness_id": self.lead_spec["id"],
                    "harness_name": lead_name,
                    "model_id": self.lead_spec["effective_model"],
                    "status": "running",
                    "elapsed_ms": None,
                    "usage": empty_token_usage(),
                },
                "branches": [],
            }
            self.turn_meta["collaboration_meta"] = cm
        else:
            cm.setdefault("dispatch_mode", self.dispatch_mode)
            cm.setdefault("max_concurrency", self.max_concurrency)
        return cm

    def _sync_and_publish_meta(self) -> None:
        cm = self.ensure_collaboration_meta()
        ledger = self.orch.ledgers.load(self.sid, self.session_root)
        for t in ledger.get("turns", []):
            if t.get("turn_id") == self.turn_id:
                t["collaboration_meta"] = copy.deepcopy(cm)
                t["token_usage"] = copy.deepcopy(
                    self.turn_meta.get("token_usage") or empty_token_usage()
                )
                break
        for msg in reversed(ledger.get("messages", [])):
            if msg.get("role") == "assistant" and msg.get("turn_id") == self.turn_id:
                msg["collaboration_meta"] = copy.deepcopy(cm)
                break
        self.orch.ledgers.save(self.sid, self.session_root, ledger)
        self.orch._publish(self.sid, "turn_meta", copy.deepcopy(self.turn_meta))

    def _scan_workspace_diff(
        self,
        *,
        attr: dict[str, Any],
        branch: dict[str, Any],
    ) -> list[str]:
        current_files = self.ws.list_files()
        added: list[str] = []
        ledger = self.orch.ledgers.load(self.sid, self.session_root)
        file_attrs = ledger.setdefault("file_attributions", {})
        cm = self.ensure_collaboration_meta()
        all_branches: list[dict[str, Any]] = cm.get("branches") or []
        for item in current_files:
            rel = str(item.get("path") or "")
            if not rel or rel in self._known_files:
                continue
            self._known_files.add(rel)
            added.append(rel)
            owner_branch = branch
            for candidate in all_branches:
                adir = str(candidate.get("artifact_dir") or "").rstrip("/")
                if adir and rel.startswith(f"{adir}/"):
                    owner_branch = candidate
                    break
            owner_attr = {
                "agent_label": owner_branch.get("agent_label") or attr.get("agent_label"),
                "collab_branch_id": owner_branch.get("collab_branch_id")
                or attr.get("collab_branch_id"),
                "harness_id": owner_branch.get("harness_id") or attr.get("harness_id"),
                "model_id": owner_branch.get("model_id") or attr.get("model_id"),
            }
            if rel not in file_attrs:
                file_attrs[rel] = copy.deepcopy(owner_attr)
            if rel not in owner_branch["artifact_paths"]:
                owner_branch["artifact_paths"].append(rel)
            enriched = {**item, **owner_attr}
            self.orch._publish(self.sid, "workspace_file", enriched)
        if added:
            ledger["workspace_files"] = current_files
            self.orch.ledgers.save(self.sid, self.session_root, ledger)
        return added

    async def spawn(
        self,
        *,
        title: str,
        task: str,
        role: str = "",
        read_only: bool = False,
        branch_prefix: str = "sub",
    ) -> dict[str, Any]:
        """Spawn a bounded-concurrency single-level subagent and return its handle metadata immediately."""
        clean_title = str(title or "").strip()[:80]
        clean_task = str(task or "").strip()[:12000]
        clean_role = str(role or "").strip()[:60] or clean_title
        if len(clean_title) < 2 or len(clean_task) < 8:
            raise HarnessRuntimeError(
                "子智能体 title（至少 2 字）与 task（至少 8 字）为必填字段",
                "invalid_subagent_request",
                422,
            )

        async with self._lock:
            if self._is_cancelled():
                raise HarnessRuntimeError("父轮次已停止，无法派生新子智能体", "turn_cancelled", 409)
            if len(self._handles) >= self.max_subagents:
                raise HarnessRuntimeError(
                    f"单轮最多派生 {self.max_subagents} 个子智能体，请先汇总现有分支结果",
                    "subagent_limit_exceeded",
                    429,
                )
            self._seq += 1
            idx = self._seq
            slug = _slugify_subagent_token(clean_title, f"worker{idx}")
            branch_id = f"{branch_prefix}-{idx:02d}-{slug}"
            subagent_id = f"sa-{self.turn_id[-6:]}-{idx:02d}-{uuid4().hex[:6]}"
            artifact_dir = f"artifacts/subagents/{branch_id}"
            summary_file = f"{artifact_dir}/summary.md"
            harness_name = normalize_harness_display_name(
                self.lead_spec.get("name") or self.lead_spec["id"]
            )

            branch_meta: dict[str, Any] = {
                "subagent_id": subagent_id,
                "collab_branch_id": branch_id,
                "agent_label": clean_title,
                "role": clean_role,
                "task_title": clean_title,
                "task_prompt": clean_task,
                "read_only": bool(read_only),
                "harness_id": self.lead_spec["id"],
                "harness_name": harness_name,
                "model_id": self.lead_spec["effective_model"],
                "status": "pending",
                "current_action": "排队等待并发槽位…",
                "step_count": 0,
                "elapsed_ms": None,
                "usage": empty_token_usage(),
                "error": None,
                "artifact_dir": artifact_dir,
                "summary_file": "" if read_only else summary_file,
                "artifact_paths": [],
                "summary_excerpt": "",
                "summary_truncated": False,
            }
            cm = self.ensure_collaboration_meta(stage="workers")
            cm["branches"].append(branch_meta)
            handle = _SubagentHandle(
                subagent_id=subagent_id,
                branch_id=branch_id,
                title=clean_title,
                role=clean_role,
                task_prompt=clean_task,
                read_only=bool(read_only),
                artifact_dir=artifact_dir,
                summary_file=summary_file,
                branch_meta=branch_meta,
            )
            self._handles[subagent_id] = handle
            self._order.append(subagent_id)
            self._sync_and_publish_meta()

            handle.task = asyncio.create_task(
                self._run_subagent(handle),
                name=f"fingpt-subagent-{self.sid[:8]}-{branch_id}",
            )
            active_ref = self.orch._active_turns.get(self.sid)
            if active_ref is not None:
                active_ref.sub_tasks.append(handle.task)

        log.info(
            "fingpt_subagent_spawned",
            session_id=self.sid,
            turn_id=self.turn_id,
            subagent_id=subagent_id,
            branch_id=branch_id,
            read_only=bool(read_only),
            max_concurrency=self.max_concurrency,
        )
        return {
            "subagent_id": subagent_id,
            "branch_id": branch_id,
            "title": clean_title,
            "role": clean_role,
            "status": branch_meta["status"],
            "artifact_dir": artifact_dir,
            "active_count": sum(1 for h in self._handles.values() if not h.done_event.is_set()),
            "max_concurrency": self.max_concurrency,
        }

    async def _run_subagent(self, handle: _SubagentHandle) -> dict[str, Any]:
        branch = handle.branch_meta
        attr = {
            "agent_label": handle.title,
            "collab_branch_id": handle.branch_id,
            "harness_id": self.lead_spec["id"],
            "model_id": self.lead_spec["effective_model"],
        }
        started_mono: float | None = None
        mcp_config: Any = None
        local_chunks: list[str] = []
        local_final: str | None = None
        usage = empty_token_usage()

        try:
            async with self._sem:
                if self._is_cancelled():
                    raise asyncio.CancelledError()

                started_mono = time.monotonic()
                branch["status"] = "running"
                branch["current_action"] = "正在启动独立研究上下文…"
                self._sync_and_publish_meta()

                if not handle.read_only:
                    (self.ws.root / handle.artifact_dir).mkdir(parents=True, exist_ok=True)

                child_turn_id = f"{self.turn_id}-{handle.branch_id}"
                mcp_config = self.orch.mcp_bridge.prepare_turn_config(
                    session_root=self.session_root,
                    session_id=self.sid,
                    turn_id=child_turn_id,
                    harness_id=self.lead_spec["id"],
                    as_of=self.effective_as_of,
                    allow_subagents=False,
                )
                adapter_mode = "quick" if handle.read_only else self.effective_mode
                sys_instructions = _build_subagent_system_instructions(
                    workspace_dir=self.ws.root,
                    branch_id=handle.branch_id,
                    title=handle.title,
                    role=handle.role,
                    artifact_dir=handle.artifact_dir,
                    as_of=self.effective_as_of,
                    explicit_skills_block=self.explicit_skills_block,
                    read_only=handle.read_only,
                    deep_research=self.effective_deep and not handle.read_only,
                )

                adapter, fallback_adapter, _ = _make_adapter_for_spec(self.orch, self.lead_spec)
                handle.adapter = adapter
                active_ref = self.orch._active_turns.get(self.sid)
                if active_ref is not None:
                    active_ref.register_adapter(adapter)
                    if fallback_adapter is not None:
                        active_ref.register_adapter(fallback_adapter)

                ctx = _build_adapter_ctx(
                    self.orch,
                    sid=self.sid,
                    turn_id=child_turn_id,
                    spec=self.lead_spec,
                    mode=adapter_mode,
                    prompt=handle.task_prompt,
                    system_instructions=sys_instructions,
                    workspace_dir=self.ws.root,
                    mcp_config=mcp_config,
                )

                emitted_visible = False

                async def _drain(cur_adapter: HarnessAdapter) -> None:
                    nonlocal usage, local_final, emitted_visible
                    async for ev in cur_adapter.stream_turn(ctx):
                        if self._is_cancelled():
                            break
                        kind = ev.kind
                        data = ev.data or {}
                        ledger = self.orch.ledgers.load(self.sid, self.session_root)

                        if kind in {"narration", "narration_delta"}:
                            txt = str(data.get("text") or "").strip()
                            if txt:
                                emitted_visible = True
                                raw_nid = str(data.get("id") or f"narration-{uuid4().hex[:6]}")
                                nid = f"tl-{handle.branch_id}:{raw_nid}"
                                tl = upsert_timeline_item(
                                    ledger,
                                    item_id=nid,
                                    turn_id=self.turn_id,
                                    item_type="narration",
                                    kind="narration",
                                    status="info",
                                    summary=txt[:240],
                                    detail=txt[:1600],
                                    append_summary=(kind == "narration_delta"),
                                    **attr,
                                )
                                self.orch.ledgers.save(self.sid, self.session_root, ledger)
                                self.orch._publish(self.sid, "narration", copy.deepcopy(tl))
                                self.orch._publish(self.sid, "timeline", copy.deepcopy(tl))
                                next_action = txt.splitlines()[0].strip()[:80]
                                if next_action and branch.get("current_action") != next_action:
                                    branch["current_action"] = next_action
                                    self._sync_and_publish_meta()

                        elif kind in {"thinking", "thinking_delta"}:
                            txt = str(data.get("text") or "").strip()
                            if txt:
                                emitted_visible = True
                                is_delta = kind == "thinking_delta"
                                raw_sid = str(data.get("id") or f"thinking-{child_turn_id}")
                                step_id = f"{handle.branch_id}:{raw_sid}"
                                if step_id not in handle.seen_step_ids:
                                    handle.seen_step_ids.add(step_id)
                                    branch["step_count"] = len(handle.seen_step_ids)
                                step = upsert_step(
                                    ledger,
                                    step_id=step_id,
                                    turn_id=self.turn_id,
                                    kind="thinking",
                                    title=str(data.get("title") or "推理思考"),
                                    status=(
                                        "running"
                                        if is_delta
                                        else str(data.get("status") or "completed")
                                    ),
                                    summary=txt[:4000],
                                    **attr,
                                )
                                tl = upsert_timeline_item(
                                    ledger,
                                    item_id=f"tl-{step_id}",
                                    turn_id=self.turn_id,
                                    item_type="action",
                                    kind="thinking",
                                    status="running" if is_delta else "completed",
                                    summary=txt[:240],
                                    detail=txt[:1600],
                                    append_summary=is_delta,
                                    **attr,
                                )
                                self.orch.ledgers.save(self.sid, self.session_root, ledger)
                                self.orch._publish(self.sid, "thinking", copy.deepcopy(step))
                                self.orch._publish(self.sid, "timeline", copy.deepcopy(tl))
                                if branch.get("current_action") != "正在推理分析…":
                                    branch["current_action"] = "正在推理分析…"
                                    self._sync_and_publish_meta()

                        elif kind in {"plan", "plan_update"}:
                            items = normalize_plan_items(data.get("items"), turn_id=self.turn_id)
                            if items:
                                emitted_visible = True
                                for item in items:
                                    item.update(attr)
                                self.orch._publish(self.sid, "plan", items)

                        elif kind == "tool_call":
                            emitted_visible = True
                            raw_tool = str(data.get("tool_name") or "tool")
                            inner_tool, inner_args = unwrap_tool_call(
                                raw_tool, data.get("arguments")
                            )
                            skill_id, skill_name = extract_skill_identity(
                                inner_tool, inner_args, None
                            )
                            if skill_id and not skill_name:
                                skill_name = self.orch._lookup_skill_name(skill_id)
                            raw_cid = str(data.get("call_id") or f"call-{uuid4().hex[:8]}")
                            cid = f"{handle.branch_id}:{raw_cid}"
                            summary_label = format_tool_summary(
                                inner_tool,
                                inner_args,
                                skill_name=skill_name,
                                skill_id=skill_id,
                            )
                            if cid not in handle.seen_step_ids:
                                handle.seen_step_ids.add(cid)
                                branch["step_count"] = len(handle.seen_step_ids)
                            step = upsert_step(
                                ledger,
                                step_id=cid,
                                turn_id=self.turn_id,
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
                                turn_id=self.turn_id,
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
                            self.orch.ledgers.save(self.sid, self.session_root, ledger)
                            self.orch._publish(self.sid, "tool_call", copy.deepcopy(step))
                            self.orch._publish(self.sid, "timeline", copy.deepcopy(tl))
                            branch["current_action"] = format_subagent_live_action(
                                inner_tool, summary_label, done=False, failed=False
                            )
                            self._sync_and_publish_meta()

                        elif kind == "tool_result":
                            emitted_visible = True
                            raw_tool = str(data.get("tool_name") or "tool")
                            inner_tool, inner_args = unwrap_tool_call(
                                raw_tool, data.get("arguments")
                            )
                            result_val = data.get("result")
                            skill_id, skill_name = extract_skill_identity(
                                inner_tool, inner_args, result_val
                            )
                            if skill_id and not skill_name:
                                skill_name = self.orch._lookup_skill_name(skill_id)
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
                                    turn_id=self.turn_id,
                                    tool_name=inner_tool,
                                    arguments=inner_args,
                                    result=result_val,
                                )
                                q_group = format_source_query_group(inner_tool, inner_args)
                                for src in extracted:
                                    if q_group:
                                        src["query_group"] = q_group
                                    src.update(attr)
                                    self.orch._publish(self.sid, "source", copy.deepcopy(src))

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
                            cid = f"{handle.branch_id}:{raw_cid}"
                            if cid not in handle.seen_step_ids:
                                handle.seen_step_ids.add(cid)
                                branch["step_count"] = len(handle.seen_step_ids)
                            summary_label = format_tool_summary(
                                inner_tool,
                                inner_args,
                                skill_name=skill_name,
                                skill_id=skill_id,
                            )
                            step = upsert_step(
                                ledger,
                                step_id=cid,
                                turn_id=self.turn_id,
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
                                turn_id=self.turn_id,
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
                            self.orch.ledgers.save(self.sid, self.session_root, ledger)
                            self.orch._publish(self.sid, "tool_call", copy.deepcopy(step))
                            self.orch._publish(self.sid, "timeline", copy.deepcopy(tl))
                            if not is_datahub_tool(inner_tool):
                                self._scan_workspace_diff(attr=attr, branch=branch)
                            branch["current_action"] = format_subagent_live_action(
                                inner_tool, summary_label, done=True, failed=is_failed
                            )
                            self._sync_and_publish_meta()

                        elif kind == "source":
                            emitted_visible = True
                            src = append_source(
                                ledger,
                                turn_id=self.turn_id,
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
                            self.orch.ledgers.save(self.sid, self.session_root, ledger)
                            self.orch._publish(self.sid, "source", copy.deepcopy(src))

                        elif kind == "workspace_file_hint":
                            self._scan_workspace_diff(attr=attr, branch=branch)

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
                            usage = merge_token_usage(usage, usage_payload)

                        elif kind == "error":
                            err_msg = str(
                                data.get("message") or data.get("code") or "子智能体执行异常"
                            )
                            raise RuntimeError(err_msg)

                try:
                    await _drain(adapter)
                except AcpHandshakeError as exc:
                    if (
                        isinstance(adapter, AcpAdapter)
                        and fallback_adapter is not None
                        and not emitted_visible
                    ):
                        log.warning(
                            "fingpt_subagent_acp_fallback",
                            session_id=self.sid,
                            branch_id=handle.branch_id,
                            reason=str(exc),
                        )
                        handle.adapter = fallback_adapter
                        await _drain(fallback_adapter)
                    else:
                        raise

                full_text = (local_final or "".join(local_chunks)).strip()
                handle.full_text = full_text

                if not handle.read_only and full_text:
                    summary_abs = self.ws.root / handle.summary_file
                    if not summary_abs.exists():
                        summary_abs.parent.mkdir(parents=True, exist_ok=True)
                        summary_abs.write_text(
                            f"# {handle.title}\n\n{full_text}\n",
                            encoding="utf-8",
                        )

                self._scan_workspace_diff(attr=attr, branch=branch)

                elapsed_ms = int((time.monotonic() - started_mono) * 1000) if started_mono else 0
                if not full_text and not branch["artifact_paths"]:
                    raise RuntimeError("子智能体提前结束且未产出结论或文件（可由总智能体补查）")
                branch["status"] = "completed"
                branch["current_action"] = ""
                branch["elapsed_ms"] = elapsed_ms
                branch["usage"] = copy.deepcopy(usage)
                branch["summary_excerpt"] = (
                    full_text[:1200] if full_text else "已完成产物沉淀（详见工作区文件）"
                )
                branch["summary_truncated"] = len(full_text) > 1200
                branch["error"] = None
                self._sync_and_publish_meta()

                payload = {
                    "subagent_id": handle.subagent_id,
                    "branch_id": handle.branch_id,
                    "title": handle.title,
                    "role": handle.role,
                    "status": "completed",
                    "elapsed_ms": elapsed_ms,
                    "step_count": branch["step_count"],
                    "artifact_dir": handle.artifact_dir,
                    "summary_file": (
                        handle.summary_file
                        if (not handle.read_only and (self.ws.root / handle.summary_file).exists())
                        else ""
                    ),
                    "artifact_paths": list(branch["artifact_paths"]),
                    "summary": full_text[:6000] if full_text else branch["summary_excerpt"],
                    "error": None,
                }
                handle.result_payload = payload
                log.info(
                    "fingpt_subagent_completed",
                    session_id=self.sid,
                    turn_id=self.turn_id,
                    branch_id=handle.branch_id,
                    elapsed_ms=elapsed_ms,
                    steps=branch["step_count"],
                    artifacts=len(branch["artifact_paths"]),
                )
                return payload

        except asyncio.CancelledError:
            elapsed_ms = int((time.monotonic() - started_mono) * 1000) if started_mono else 0
            branch["status"] = "cancelled"
            branch["current_action"] = ""
            branch["elapsed_ms"] = elapsed_ms
            branch["usage"] = copy.deepcopy(usage)
            branch["error"] = "已随父轮次取消"
            self._sync_and_publish_meta()
            handle.result_payload = {
                "subagent_id": handle.subagent_id,
                "branch_id": handle.branch_id,
                "title": handle.title,
                "role": handle.role,
                "status": "cancelled",
                "elapsed_ms": elapsed_ms,
                "artifact_dir": handle.artifact_dir,
                "artifact_paths": list(branch["artifact_paths"]),
                "summary": "",
                "error": "已随父轮次取消",
            }
            raise
        except Exception as exc:  # noqa: BLE001
            elapsed_ms = int((time.monotonic() - started_mono) * 1000) if started_mono else 0
            err_text = str(exc).strip()[:300] or type(exc).__name__
            branch["status"] = "failed"
            branch["current_action"] = ""
            branch["elapsed_ms"] = elapsed_ms
            branch["usage"] = copy.deepcopy(usage)
            branch["error"] = err_text
            self._sync_and_publish_meta()
            log.warning(
                "fingpt_subagent_failed",
                session_id=self.sid,
                turn_id=self.turn_id,
                branch_id=handle.branch_id,
                error=err_text,
            )
            payload = {
                "subagent_id": handle.subagent_id,
                "branch_id": handle.branch_id,
                "title": handle.title,
                "role": handle.role,
                "status": "failed",
                "elapsed_ms": elapsed_ms,
                "step_count": branch["step_count"],
                "artifact_dir": handle.artifact_dir,
                "summary_file": "",
                "artifact_paths": list(branch["artifact_paths"]),
                "summary": (local_final or "".join(local_chunks)).strip()[:2000],
                "error": err_text,
            }
            handle.result_payload = payload
            return payload
        finally:
            if mcp_config is not None:
                mcp_config.cleanup()
            handle.done_event.set()

    async def wait(
        self,
        *,
        subagent_ids: list[str] | None = None,
        wait_all: bool = True,
        timeout_seconds: float = DEFAULT_WAIT_TIMEOUT_SECONDS,
    ) -> dict[str, Any]:
        """Wait for specified (or all) subagents in bounded time slices to avoid MCP timeouts."""
        target_ids = list(subagent_ids) if subagent_ids else list(self._order)
        handles = [self._handles[sid] for sid in target_ids if sid in self._handles]
        missing_ids = [sid for sid in target_ids if sid not in self._handles]
        bounded_timeout = max(1.0, min(MAX_WAIT_TIMEOUT_SECONDS, float(timeout_seconds)))

        pending_tasks = [
            h.task for h in handles if h.task is not None and not h.done_event.is_set()
        ]
        if pending_tasks:
            return_when = asyncio.ALL_COMPLETED if wait_all else asyncio.FIRST_COMPLETED
            await asyncio.wait(pending_tasks, timeout=bounded_timeout, return_when=return_when)

        completed: list[dict[str, Any]] = []
        running: list[dict[str, Any]] = []
        for h in handles:
            if h.done_event.is_set() and h.result_payload is not None:
                completed.append(copy.deepcopy(h.result_payload))
            else:
                running.append(
                    {
                        "subagent_id": h.subagent_id,
                        "branch_id": h.branch_id,
                        "title": h.title,
                        "status": h.branch_meta.get("status", "running"),
                        "step_count": h.branch_meta.get("step_count", 0),
                    }
                )

        all_done = len(running) == 0
        resp: dict[str, Any] = {
            "done": all_done,
            "completed": completed,
            "running": running,
            "missing_ids": missing_ids,
        }
        if not all_done:
            resp["hint"] = (
                f"仍有 {len(running)} 个子智能体运行中（已等待 {int(bounded_timeout)} 秒）；"
                "请再次调用 wait_research_subagents 继续等待其完成，或先基于已完成分支推进。"
            )
        return resp

    async def wait_all_unbounded(self) -> list[dict[str, Any]]:
        """Await every spawned subagent in this turn until completion (used by host-orchestrated outline runs)."""
        tasks = [h.task for h in self._handles.values() if h.task is not None]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        out: list[dict[str, Any]] = []
        for sid in self._order:
            h = self._handles[sid]
            if h.result_payload is not None:
                out.append(copy.deepcopy(h.result_payload))
        return out

    def total_usage(self) -> dict[str, Any]:
        usages = [h.branch_meta.get("usage") for h in self._handles.values()]
        return sum_token_usage(*usages) if usages else empty_token_usage()

    async def cancel_all(self) -> None:
        """Stop all running child adapters and cancel pending subagent tasks."""
        self._cancelled = True
        pending_tasks: list[asyncio.Task[dict[str, Any]]] = []
        for h in list(self._handles.values()):
            if h.done_event.is_set():
                continue
            if h.adapter is not None:
                try:
                    await h.adapter.stop(grace_seconds=1.5)
                except Exception as exc:  # noqa: BLE001
                    log.debug(
                        "fingpt_subagent_stop_ignored",
                        branch_id=h.branch_id,
                        error_type=type(exc).__name__,
                    )
            if h.task is not None and not h.task.done():
                h.task.cancel()
                pending_tasks.append(h.task)
        if pending_tasks:
            await asyncio.gather(*pending_tasks, return_exceptions=True)


async def run_confirmed_outline_turn(
    orch: FinGPTHarnessOrchestrator,
    *,
    sid: str,
    turn_id: str,
    confirmed_outline: dict[str, Any],
    base_context_prompt: str,
    lead_spec: dict[str, Any],
    turn_meta: dict[str, Any],
    effective_mode: str,
    effective_deep: bool,
    effective_as_of: str | None,
    explicit_skills_block: str,
    compare_mode: bool = False,
    max_concurrency: int = MAX_CONCURRENT_SUBAGENTS,
) -> None:
    """Execute a confirmed `/plan` outline via parallel chapter subagents (cap 5) + lead synthesis."""
    session_root = orch.store.directory(sid)
    ws = orch._workspace(sid)
    turn_started = time.monotonic()

    all_chapters = list(confirmed_outline["chapters"])
    supplement_note = str(confirmed_outline.get("supplement_note") or "").strip()
    research_chapters, synthesis_chapters = partition_outline_chapters(all_chapters)

    ledger_init = orch.ledgers.load(sid, session_root)
    prior_plan_excerpt = ""
    source_tid = str(confirmed_outline.get("source_turn_id") or "").strip()
    for msg in reversed(ledger_init.get("messages", [])):
        if (
            msg.get("role") == "assistant"
            and msg.get("turn_id") != turn_id
            and (not source_tid or msg.get("turn_id") == source_tid)
        ):
            txt = str(msg.get("text") or "").strip()
            if txt:
                prior_plan_excerpt = txt[:3200]
                break

    sub_session = TurnSubagentSession(
        orch,
        sid=sid,
        turn_id=turn_id,
        lead_spec=lead_spec,
        turn_meta=turn_meta,
        effective_mode=effective_mode,
        effective_deep=effective_deep,
        effective_as_of=effective_as_of,
        explicit_skills_block=explicit_skills_block,
        dispatch_mode="outline_parallel",
        max_concurrency=max_concurrency,
        max_subagents=max(MAX_SUBAGENTS_PER_TURN, len(research_chapters) + 4),
    )
    orch._register_turn_subagents(turn_id, sub_session)

    lead_mcp_config: Any = None
    lead_usage = empty_token_usage()

    try:
        cm = sub_session.ensure_collaboration_meta(stage="workers")
        cm["outline_chapters"] = all_chapters
        cm["synthesis_chapters"] = synthesis_chapters
        sub_session._sync_and_publish_meta()

        # Initialize `artifacts/todo.md` with the exact confirmed 2-level tree before fanning out.
        try:
            todo_rel = "artifacts/todo.md"
            todo_path = ws.resolve_safe_path(todo_rel, must_exist=False)
            todo_path.parent.mkdir(parents=True, exist_ok=True)
            todo_path.write_text(
                format_confirmed_outline_todo_markdown(confirmed_outline),
                encoding="utf-8",
            )
            sub_session._known_files.add(todo_rel)
            init_files = ws.list_files()
            ledger_todo = orch.ledgers.load(sid, session_root)
            ledger_todo["workspace_files"] = init_files
            orch.ledgers.save(sid, session_root, ledger_todo)
            orch._publish_snapshot(sid)
        except OSError as exc:
            log.warning(
                "fingpt_confirmed_outline_todo_init_failed",
                session_id=sid,
                turn_id=turn_id,
                error_type=type(exc).__name__,
            )

        # ── Stage 1: Fan-out independent research chapters (up to 5 concurrent) ──
        chapter_spec_by_title = {
            str(item.get("title") or "").strip(): item
            for item in (confirmed_outline.get("chapter_specs") or [])
            if isinstance(item, dict) and str(item.get("title") or "").strip()
        }
        overview_lines: list[str] = []
        for i, c in enumerate(all_chapters, start=1):
            overview_lines.append(f"{i}. {c}")
            spec_item = chapter_spec_by_title.get(c)
            for s_idx, raw_sub in enumerate((spec_item or {}).get("subtasks") or [], start=1):
                clean_sub = strip_subtask_number_prefix(raw_sub)
                if clean_sub:
                    overview_lines.append(f"  {i}.{s_idx} {clean_sub}")
        outline_overview = "\n".join(overview_lines)
        baseline_block = (
            f"【前置 /plan 轻量核查与基准口径（共享参考，避免口径打架）】\n{prior_plan_excerpt}"
            if prior_plan_excerpt
            else ""
        )
        supplement_block = (
            f"【用户补充要求与确认说明（必须严格遵循）】\n{supplement_note}"
            if supplement_note
            else ""
        )

        for idx, chapter_title in enumerate(research_chapters, start=1):
            chapter_spec = chapter_spec_by_title.get(chapter_title)
            sub_prompt_parts = [
                f"【总研究提纲全局视图（你只需负责第 {idx} 项，其余章节由并行子智能体或总智能体负责）】\n{outline_overview}",
                f"【你的专属负责章节】\n第 {idx} 章：{chapter_title}",
            ]
            chapter_subtasks = [
                strip_subtask_number_prefix(st)
                for st in ((chapter_spec or {}).get("subtasks") or [])
                if strip_subtask_number_prefix(st)
            ]
            if chapter_subtasks:
                subtask_lines = "\n".join(
                    f"- [ ] {idx}.{s_idx} {st}"
                    for s_idx, st in enumerate(chapter_subtasks, start=1)
                )
                sub_prompt_parts.append(
                    f"【本章节已确认的二级子任务清单（完成后请逐项核验）】\n{subtask_lines}"
                )
            spec_directives = format_chapter_spec_directives(chapter_spec)
            if spec_directives:
                sub_prompt_parts.append(
                    f"【本章专属交付与分析视角要求（用户显式指定，必须落实）】\n{spec_directives}"
                )
            if supplement_block:
                sub_prompt_parts.append(supplement_block)
            if baseline_block:
                sub_prompt_parts.append(baseline_block)
            if base_context_prompt.strip():
                sub_prompt_parts.append(
                    f"【会话上下文与锚定标的/资料】\n{base_context_prompt[:2800]}"
                )
            sub_prompt_parts.append(
                "请独立完成本章节的精准取数、定量验算、证据核查与必要图表/底稿沉淀，并输出高密度结构化章节结论。"
            )
            await sub_session.spawn(
                title=f"{idx:02d} {chapter_title}"[:76],
                role=f"第 {idx} 章专项研究",
                task="\n\n".join(sub_prompt_parts),
                read_only=False,
                branch_prefix="ch",
            )

        results = await sub_session.wait_all_unbounded()

        # ── Stage 2: Fresh Lead Synthesis (with allow_subagents=True for gap-filling!) ──
        cm = sub_session.ensure_collaboration_meta(stage="synthesis")
        cm["stage"] = "synthesis"
        cm["synthesis_status"] = "running"
        failed_branches = [r["branch_id"] for r in results if r.get("status") != "completed"]
        cm["failed_branches"] = failed_branches
        sub_session._sync_and_publish_meta()

        synth_started = time.monotonic()
        lead_mcp_config = orch.mcp_bridge.prepare_turn_config(
            session_root=session_root,
            session_id=sid,
            turn_id=turn_id,
            harness_id=lead_spec["id"],
            as_of=effective_as_of,
            allow_subagents=True,
        )

        chapter_sections: list[str] = []
        for idx, res in enumerate(results, start=1):
            bid = res["branch_id"]
            if res.get("status") == "completed":
                art_list = ", ".join(res.get("artifact_paths") or []) or "无"
                chapter_sections.append(
                    f"### 章节子智能体 {idx}：`{bid}` · {res['title']}（已完成）\n"
                    f"- 产出产物：{art_list}\n"
                    f"- 结论摘要：\n{res.get('summary') or '（见落盘文件）'}"
                )
            else:
                chapter_sections.append(
                    f"### 章节子智能体 {idx}：`{bid}` · {res['title']}（执行失败）\n"
                    f"- 失败原因：{res.get('error') or '未知错误'}\n"
                    "- 要求：若缺失关键证据，可调用 `spawn_research_subagent` 补查，或在终稿中显式披露该章节数据缺口。"
                )

        synth_chapter_lines: list[str] = []
        chapter_index_by_title = {c: idx for idx, c in enumerate(all_chapters, start=1)}
        for c in synthesis_chapters:
            c_spec = chapter_spec_by_title.get(c)
            c_num = chapter_index_by_title.get(c, len(research_chapters) + 1)
            extra_lines: list[str] = []
            for s_idx, raw_sub in enumerate((c_spec or {}).get("subtasks") or [], start=1):
                clean_sub = strip_subtask_number_prefix(raw_sub)
                if clean_sub:
                    extra_lines.append(f"    - [ ] {c_num}.{s_idx} {clean_sub}")
            spec_directives = format_chapter_spec_directives(c_spec)
            if spec_directives:
                extra_lines.extend(f"    {line}" for line in spec_directives.splitlines())
            if extra_lines:
                synth_chapter_lines.append(f"  - {c}\n" + "\n".join(extra_lines))
            else:
                synth_chapter_lines.append(f"  - {c}")
        synth_chapters_clause = (
            "\n- **由你亲自收口的汇总/前瞻章节**：\n" + "\n".join(synth_chapter_lines)
            if synth_chapter_lines
            else ""
        )
        compare_clause = (
            "\n- **多标的横向对比要求（`compare_mode=true`）**：终稿必须包含统一时间基准与口径的标准化横向对比主表、"
            "至少一张基期=100 归一化相对走势或核心指标对比交互活图（`artifacts/*.chart.json` v2），以及清晰的核心分歧归因与风险/配置排序。"
            if compare_mode
            else ""
        )
        as_of_clause = (
            f"\n- 历史研究时点约束（PIT as_of）：{effective_as_of}，严禁使用晚于该日期的未来信息。"
            if effective_as_of
            else ""
        )
        skills_clause = (
            f"\n\n{explicit_skills_block.strip()}" if explicit_skills_block.strip() else ""
        )

        synth_sys = (
            "你是 Research Workbench FinGPT 的总研究智能体（Lead Synthesis），负责直接向投资人交付机构级中文深度研报，不是代码工程 Agent。\n"
            "- **输出身份与交付铁律（最高优先级）**：\n"
            "  1. 严禁读取宿主用户目录的全局编程规则文件（如 `~/.codex/*`、`~/.claude/*`），**严禁使用「改了什么 / 结果如何 / 后续注意点」三段式代码交付模板**。\n"
            "  2. **完整深度研报正文必须直接输出在你的最终回复中**（可顺手落盘 `artifacts/final_report.md`，但绝不允许把研报只写进文件后在回复里只给简短交付摘要）。\n"
            "- 前置各独立章节已由分章子智能体在干净上下文中取证并落盘；你现在处于全新的终稿汇总上下文。\n"
            "- 请综合全部章节子智能体的研究成果、工作区底表/活图与共享来源账本，撰写出结构完整、口径一致、逻辑严密、文风统一的机构级完整深度研报。\n"
            "- 若发现章节间数据矛盾或个别关键指标缺口，你可直接调用 `rwb-datahub` 工具或 `spawn_research_subagent` 补查核验；若某子智能体失败且无法补全，必须在终稿中显式披露缺口，严禁伪造数据。\n"
            "- 正文使用行内 `[S1]` 编号引用、内嵌交互活图 `![标题](artifacts/...)`（仅内嵌符合 RWB v2 `version:2` + `x_axis`/`series` 规范的 `.chart.json`，严禁 ECharts `option` 外壳）与可点击产物链接 `[底表](artifacts/...)`；禁止在文末罗列裸 URL 清单或文件清单（右侧研究空间已托管）。\n"
            f"{build_citation_discipline_rule()}"
            f"{synth_chapters_clause}"
            f"{compare_clause}"
            f"{as_of_clause}"
            f"{skills_clause}"
        )

        synth_prompt_parts = [
            f"【用户确认的研究提纲（共 {len(all_chapters)} 项）】\n{outline_overview}",
        ]
        if supplement_block:
            synth_prompt_parts.append(supplement_block)
        synth_prompt_parts.append(
            "【各分章子智能体独立研究成果汇总】\n\n" + "\n\n".join(chapter_sections)
        )
        synth_ledger = orch.ledgers.load(sid, session_root)
        synth_source_ledger = build_authoritative_source_ledger_block(
            synth_ledger.get("sources") or [],
            workspace_files=ws.list_files(),
        )
        if synth_source_ledger:
            synth_prompt_parts.append(synth_source_ledger)
        synth_prompt_parts.append(
            "请基于以上全部真实章节证据与工作区产物，完成交叉核验并直接撰写最终机构级中文深度研报。"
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
            turn_id=f"{turn_id}-synthesis",
            spec=lead_spec,
            mode=effective_mode,
            prompt="\n\n".join(synth_prompt_parts),
            system_instructions=synth_sys,
            workspace_dir=ws.root,
            mcp_config=lead_mcp_config,
        )

        synth_chunks: list[str] = []
        synth_final: str | None = None
        emitted_synth = False

        def _sync_lead_workspace_files(ledger: dict[str, Any]) -> bool:
            """Detect newly created Lead Synthesis workspace artifacts and publish events."""
            current_files = sub_session.ws.list_files()
            added_any = False
            for item in current_files:
                rel = str(item.get("path") or "")
                if not rel or rel in sub_session._known_files:
                    continue
                sub_session._known_files.add(rel)
                added_any = True
                sub_session.orch._publish(sid, "workspace_file", copy.deepcopy(item))
            if added_any or ledger.get("workspace_files") != current_files:
                ledger["workspace_files"] = current_files
                return True
            return False

        last_delta_save_mono = 0.0

        async def _drain_synthesis(cur_adapter: HarnessAdapter) -> None:
            nonlocal lead_usage, synth_final, emitted_synth, last_delta_save_mono
            async for ev in cur_adapter.stream_turn(synth_ctx):
                if sub_session._is_cancelled():
                    break
                kind = ev.kind
                data = ev.data or {}

                if kind == "answer_delta":
                    chunk = str(data.get("text") or "")
                    if chunk:
                        emitted_synth = True
                        synth_chunks.append(chunk)
                        orch._publish(sid, "delta", {"turn_id": turn_id, "text": chunk})
                        now_mono = time.monotonic()
                        if now_mono - last_delta_save_mono >= 0.3:
                            last_delta_save_mono = now_mono
                            ledger = orch.ledgers.load(sid, session_root)
                            for msg in reversed(ledger.get("messages", [])):
                                if msg.get("role") == "assistant" and msg.get("turn_id") == turn_id:
                                    msg["text"] = "".join(synth_chunks)
                                    break
                            orch.ledgers.save(sid, session_root, ledger)
                    continue

                ledger = orch.ledgers.load(sid, session_root)

                if kind in {"answer_final", "final_answer"}:
                    txt = str(data.get("text") or "").strip()
                    if txt:
                        emitted_synth = True
                        synth_final = txt
                        for msg in reversed(ledger.get("messages", [])):
                            if msg.get("role") == "assistant" and msg.get("turn_id") == turn_id:
                                msg["text"] = txt
                                break
                        orch.ledgers.save(sid, session_root, ledger)
                        if not synth_chunks:
                            orch._publish(sid, "delta", {"turn_id": turn_id, "text": txt})

                elif kind in {"narration", "narration_delta"}:
                    txt = str(data.get("text") or "").strip()
                    if txt:
                        emitted_synth = True
                        raw_nid = str(data.get("id") or f"narration-{uuid4().hex[:6]}")
                        nid = f"tl-synth:{raw_nid}"
                        tl = upsert_timeline_item(
                            ledger,
                            item_id=nid,
                            turn_id=turn_id,
                            item_type="narration",
                            kind="narration",
                            status="info",
                            summary=txt[:240],
                            detail=txt[:1600],
                            append_summary=(kind == "narration_delta"),
                        )
                        orch.ledgers.save(sid, session_root, ledger)
                        orch._publish(sid, "narration", copy.deepcopy(tl))
                        orch._publish(sid, "timeline", copy.deepcopy(tl))

                elif kind in {"thinking", "thinking_delta"}:
                    txt = str(data.get("text") or "").strip()
                    if txt:
                        emitted_synth = True
                        is_delta = kind == "thinking_delta"
                        raw_sid = str(data.get("id") or f"think-{turn_id}")
                        step_id = f"synth:{raw_sid}"
                        step = upsert_step(
                            ledger,
                            step_id=step_id,
                            turn_id=turn_id,
                            kind="thinking",
                            title="总智能体汇总思考",
                            status=(
                                "running" if is_delta else str(data.get("status") or "completed")
                            ),
                            summary=txt[:4000],
                        )
                        tl = upsert_timeline_item(
                            ledger,
                            item_id=f"tl-{step_id}",
                            turn_id=turn_id,
                            item_type="action",
                            kind="thinking",
                            status="running" if is_delta else "completed",
                            summary=txt[:240],
                            detail=txt[:1600],
                            append_summary=is_delta,
                        )
                        orch.ledgers.save(sid, session_root, ledger)
                        orch._publish(sid, "thinking", copy.deepcopy(step))
                        orch._publish(sid, "timeline", copy.deepcopy(tl))

                elif kind == "tool_call":
                    emitted_synth = True
                    raw_tool = str(data.get("tool_name") or "tool")
                    inner_tool, inner_args = unwrap_tool_call(raw_tool, data.get("arguments"))
                    raw_cid = str(data.get("call_id") or f"call-{uuid4().hex[:8]}")
                    cid = f"synth:{raw_cid}"
                    summary_label = format_tool_summary(inner_tool, inner_args)
                    step = upsert_step(
                        ledger,
                        step_id=cid,
                        turn_id=turn_id,
                        kind="tool_call",
                        title=summary_label,
                        tool_name=inner_tool,
                        status="running",
                        arguments=inner_args,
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
                    )
                    if not is_datahub_tool(inner_tool):
                        _sync_lead_workspace_files(ledger)
                    orch.ledgers.save(sid, session_root, ledger)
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
                        else str(result_val or "")[:1200]
                    )
                    clean_detail = (
                        unwrap_mcp_error_message(raw_summary) if is_failed else raw_summary
                    )
                    raw_cid = str(data.get("call_id") or f"call-{inner_tool}")
                    cid = f"synth:{raw_cid}"
                    summary_label = format_tool_summary(inner_tool, inner_args)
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
                        duration_ms=data.get("duration_ms"),
                    )
                    if not is_datahub_tool(inner_tool):
                        _sync_lead_workspace_files(ledger)
                    orch.ledgers.save(sid, session_root, ledger)
                    orch._publish(sid, "tool_call", copy.deepcopy(step))
                    orch._publish(sid, "timeline", copy.deepcopy(tl))

                elif kind == "usage":
                    usage_payload = (
                        data.get("token_usage")
                        if isinstance(data.get("token_usage"), dict)
                        else data
                    )
                    lead_usage = merge_token_usage(lead_usage, usage_payload)

                elif kind == "error":
                    raise RuntimeError(
                        str(data.get("message") or data.get("code") or "总智能体汇总失败")
                    )

        try:
            await _drain_synthesis(lead_adapter)
        except AcpHandshakeError as exc:
            if (
                isinstance(lead_adapter, AcpAdapter)
                and lead_fallback is not None
                and not emitted_synth
            ):
                log.warning(
                    "fingpt_outline_synth_acp_fallback",
                    session_id=sid,
                    turn_id=turn_id,
                    reason=str(exc),
                )
                await _drain_synthesis(lead_fallback)
            else:
                raise

        synth_elapsed_ms = int((time.monotonic() - synth_started) * 1000)
        total_elapsed_ms = int((time.monotonic() - turn_started) * 1000)
        final_text = (synth_final or "".join(synth_chunks)).strip()

        # Reclaim any still-running dynamic gap-check subagents spawned during synthesis.
        await sub_session.cancel_all()

        ledger = orch.ledgers.load(sid, session_root)
        ledger["sources"] = deduplicate_sources(ledger.get("sources") or [])
        if final_text and ledger.get("sources"):
            reconciled = reconcile_report_citations(
                final_text,
                ledger.get("sources") or [],
                ledger=ledger,
                turn_id=turn_id,
                workspace_files=ws.list_files(),
            )
            final_text = reconciled.text

        combined_usage = sum_token_usage(sub_session.total_usage(), lead_usage)
        cm = sub_session.ensure_collaboration_meta(stage="completed")
        cm["stage"] = "completed"
        cm["synthesis_status"] = "completed"
        cm["lead"]["status"] = "completed"
        cm["lead"]["elapsed_ms"] = synth_elapsed_ms
        cm["lead"]["usage"] = copy.deepcopy(lead_usage)

        turn_meta["status"] = "completed"
        turn_meta["duration_ms"] = total_elapsed_ms
        turn_meta["token_usage"] = copy.deepcopy(combined_usage)
        turn_meta["collaboration_meta"] = copy.deepcopy(cm)

        for t in ledger.get("turns", []):
            if t.get("turn_id") == turn_id:
                t.update(copy.deepcopy(turn_meta))
                break
        for msg in reversed(ledger.get("messages", [])):
            if msg.get("role") == "assistant" and msg.get("turn_id") == turn_id:
                msg["text"] = final_text
                msg["streaming"] = False
                msg["collaboration_meta"] = copy.deepcopy(cm)
                break
        upsert_timeline_item(
            ledger,
            item_id=f"tl-final-{turn_id}",
            turn_id=turn_id,
            item_type="final_answer",
            kind="final_answer",
            status="completed",
            summary=f"已完成 {len(results)} 路分章并行研究与总智能体汇总",
            duration_ms=total_elapsed_ms,
        )
        ledger["last_executed_harness_id"] = lead_spec["id"]
        _sync_lead_workspace_files(ledger)
        orch.ledgers.save(sid, session_root, ledger)
        row = orch.store.session(sid)
        row["status"] = "completed"
        row["updated_at"] = time.time()
        orch.store.save()

        orch._publish(sid, "turn_meta", copy.deepcopy(turn_meta))
        end_payload = {
            "session_id": sid,
            "turn_id": turn_id,
            "status": "completed",
            "text": final_text,
            "duration_ms": total_elapsed_ms,
            "token_usage": copy.deepcopy(combined_usage),
            "turn_meta": copy.deepcopy(turn_meta),
        }
        orch._publish(sid, "turn_end", copy.deepcopy(end_payload))
        orch._publish_snapshot(sid)
        orch._publish(sid, "done", copy.deepcopy(end_payload))
        log.info(
            "fingpt_outline_parallel_turn_completed",
            session_id=sid,
            turn_id=turn_id,
            chapters=len(all_chapters),
            workers=len(results),
            failed=len(failed_branches),
            duration_ms=total_elapsed_ms,
        )

    except asyncio.CancelledError:
        await sub_session.cancel_all()
        total_elapsed_ms = int((time.monotonic() - turn_started) * 1000)
        cm = sub_session.ensure_collaboration_meta(stage="completed")
        cm["synthesis_status"] = "cancelled"
        cm["lead"]["status"] = "cancelled"
        turn_meta["status"] = "stopped"
        turn_meta["duration_ms"] = total_elapsed_ms
        turn_meta["collaboration_meta"] = copy.deepcopy(cm)
        ledger = orch.ledgers.load(sid, session_root)
        for t in ledger.get("turns", []):
            if t.get("turn_id") == turn_id:
                t.update(copy.deepcopy(turn_meta))
                break
        for msg in reversed(ledger.get("messages", [])):
            if msg.get("role") == "assistant" and msg.get("turn_id") == turn_id:
                msg["streaming"] = False
                msg["collaboration_meta"] = copy.deepcopy(cm)
                break
        orch.ledgers.save(sid, session_root, ledger)
        row = orch.store.session(sid)
        row["status"] = "stopped"
        row["updated_at"] = time.time()
        orch.store.save()
        orch._publish(sid, "turn_meta", copy.deepcopy(turn_meta))
        orch._publish(sid, "turn_end", {"session_id": sid, "turn_id": turn_id, "status": "stopped"})
        orch._publish_snapshot(sid)
        orch._publish(sid, "done", {"session_id": sid, "turn_id": turn_id, "status": "stopped"})
        raise

    except Exception as exc:  # noqa: BLE001
        await sub_session.cancel_all()
        err_msg = str(exc).strip()[:400] or type(exc).__name__
        total_elapsed_ms = int((time.monotonic() - turn_started) * 1000)
        cm = sub_session.ensure_collaboration_meta(stage="completed")
        cm["synthesis_status"] = "failed"
        cm["lead"]["status"] = "failed"
        turn_meta["status"] = "failed"
        turn_meta["duration_ms"] = total_elapsed_ms
        turn_meta["error"] = err_msg
        turn_meta["collaboration_meta"] = copy.deepcopy(cm)
        ledger = orch.ledgers.load(sid, session_root)
        for t in ledger.get("turns", []):
            if t.get("turn_id") == turn_id:
                t.update(copy.deepcopy(turn_meta))
                break
        for msg in reversed(ledger.get("messages", [])):
            if msg.get("role") == "assistant" and msg.get("turn_id") == turn_id:
                msg["streaming"] = False
                msg["collaboration_meta"] = copy.deepcopy(cm)
                break
        orch.ledgers.save(sid, session_root, ledger)
        row = orch.store.session(sid)
        row["status"] = "failed"
        row["updated_at"] = time.time()
        orch.store.save()
        orch._publish(sid, "turn_meta", copy.deepcopy(turn_meta))
        orch._publish(sid, "error", {"turn_id": turn_id, "message": err_msg})
        orch._publish(
            sid,
            "turn_end",
            {"session_id": sid, "turn_id": turn_id, "status": "failed", "error": err_msg},
        )
        orch._publish_snapshot(sid)
        orch._publish(
            sid,
            "done",
            {"session_id": sid, "turn_id": turn_id, "status": "failed", "error": err_msg},
        )
        log.error(
            "fingpt_outline_parallel_turn_failed",
            session_id=sid,
            turn_id=turn_id,
            error=err_msg,
        )

    finally:
        orch._unregister_turn_subagents(turn_id)
        if lead_mcp_config is not None:
            lead_mcp_config.cleanup()
        orch._active_turns.pop(sid, None)
